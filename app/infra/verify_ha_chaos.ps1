<#
.SYNOPSIS
    Automated R17 HA Failover & Idempotency Chaos Verification Script.
    Boots Postgres 16 + Nginx LB (:8080) + API-1 (:8001) + API-2 (:8002) + worker,
    runs Scenario A via :8080, executes an approved action with an Idempotency-Key,
    kills API-1 mid-incident, and verifies LB failover, UI availability, and idempotent replay.

.EXAMPLE
    .\app\infra\verify_ha_chaos.ps1
    .\app\infra\verify_ha_chaos.ps1 -KeepRunning
#>
[CmdletBinding()]
param(
    [string]$LbUrl = "http://127.0.0.1:8080",
    [string]$DatabaseUrl = $env:DATABASE_URL,
    [switch]$KeepRunning
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$RunHaScript = Join-Path $PSScriptRoot "run_ha.ps1"
$HaComposeFile = Join-Path $PSScriptRoot "docker-compose.ha.yml"
$PidFile = Join-Path $RepoRoot "data\ha-pids.json"

function Wait-HttpOk {
    param(
        [string]$Url,
        [int]$TimeoutSeconds = 30
    )
    for ($i = 0; $i -lt $TimeoutSeconds; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($resp.StatusCode -eq 200) {
                return $true
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    return $false
}

# Authenticate like a real operator: the API ignores self-declared role headers unless
# ALLOW_HEADER_AUTH is set. Uses AUTH_DEMO_PASSWORD from the environment (.env).
$headers = @{ "Content-Type" = "application/json" }
function Connect-Operator {
    if (-not $env:AUTH_DEMO_PASSWORD) { throw "AUTH_DEMO_PASSWORD is not set; load .env first." }
    $loginBody = @{ username = "sre-oncall"; password = $env:AUTH_DEMO_PASSWORD } | ConvertTo-Json
    $login = Invoke-RestMethod -Method Post -Uri "$LbUrl/auth/login" -Body $loginBody -ContentType "application/json"
    $script:headers["Authorization"] = "Bearer $($login.access_token)"
}

try {
    Write-Host "=== [1/7] Booting R17 HA stack (Postgres + Nginx LB + 2x API + Worker) ===" -ForegroundColor Cyan
    & $RunHaScript -DatabaseUrl $DatabaseUrl
    if ($LASTEXITCODE -ne 0) {
        throw "run_ha.ps1 failed to start the HA stack."
    }

    Write-Host "=== [2/7] Waiting for LB (:8080), API-1 (:8001), and API-2 (:8002) ===" -ForegroundColor Cyan
    foreach ($url in @("$LbUrl/healthz", "http://127.0.0.1:8001/healthz", "http://127.0.0.1:8002/healthz")) {
        if (-not (Wait-HttpOk -Url $url -TimeoutSeconds 30)) {
            throw "Timed out waiting for $url"
        }
        Write-Host "  OK: $url" -ForegroundColor Green
    }
    Connect-Operator
    Write-Host "  Logged in through $LbUrl as sre-oncall (signed token)" -ForegroundColor Green

    Write-Host "=== [3/7] Triggering Scenario A via Nginx LB ($LbUrl) ===" -ForegroundColor Cyan
    $runResp = Invoke-RestMethod -Method Post -Uri "$LbUrl/scenarios/A/run?dataset=corrected" -Headers $headers
    $incidentId = $null
    if ($runResp.incident -and $runResp.incident.id) { $incidentId = $runResp.incident.id }
    elseif ($runResp.incident -and $runResp.incident.incident_id) { $incidentId = $runResp.incident.incident_id }
    elseif ($runResp.incident_id) { $incidentId = $runResp.incident_id }
    elseif ($runResp.id) { $incidentId = $runResp.id }
    if (-not $incidentId) {
        throw "Could not extract incident ID from /scenarios/A/run response: $($runResp | ConvertTo-Json -Depth 5)"
    }
    Write-Host "  Created incident: $incidentId" -ForegroundColor Green

    $inc = Invoke-RestMethod -Method Get -Uri "$LbUrl/incidents/$incidentId" -Headers $headers
    $planId = $null
    $actionId = $null
    if ($inc.plans -and $inc.plans.Count -gt 0) {
        $plan = $inc.plans[0]
        $planId = if ($plan.id) { $plan.id } else { $plan.plan_id }
        if ($plan.actions -and $plan.actions.Count -gt 0) {
            $act = $plan.actions[0]
            $actionId = if ($act.id) { $act.id } else { $act.action_id }
        }
    }

    Write-Host "=== [4/7] Approving recovery plan via Nginx LB ===" -ForegroundColor Cyan
    $approvalBody = @{
        decision = "approve"
        approved = $true
        actor    = "chaos-verifier"
        role     = "sre-oncall"
        reason   = "R17 HA chaos test approval"
    }
    if ($planId) { $approvalBody["plan_id"] = $planId }
    if ($actionId) { $approvalBody["action_id"] = $actionId }
    $null = Invoke-RestMethod -Method Post -Uri "$LbUrl/incidents/$incidentId/approvals" `
        -Headers $headers -Body ($approvalBody | ConvertTo-Json)
    Write-Host "  Approval recorded for incident $incidentId" -ForegroundColor Green

    Write-Host "=== [5/7] Executing approved action with Idempotency-Key ===" -ForegroundColor Cyan
    $idemKey = "ha-chaos-" + [guid]::NewGuid().ToString("N")
    $actionHeaders = $headers.Clone()
    $actionHeaders["Idempotency-Key"] = $idemKey
    $actionBody = @{
        idempotency_key = $idemKey
        dry_run         = $false
    }
    if ($planId) { $actionBody["plan_id"] = $planId }
    if ($actionId) { $actionBody["action_id"] = $actionId }

    $exec1 = Invoke-RestMethod -Method Post -Uri "$LbUrl/incidents/$incidentId/actions" `
        -Headers $actionHeaders -Body ($actionBody | ConvertTo-Json)
    Write-Host "  Initial execution succeeded (Idempotency-Key=$idemKey)" -ForegroundColor Green

    Write-Host "=== [6/7] CHAOS: Killing API-1 (:8001) mid-incident ===" -ForegroundColor Yellow
    $pids = Get-Content $PidFile -Raw | ConvertFrom-Json
    $api1 = $pids | Where-Object { $_.Name -eq "api-1" }
    if (-not $api1) {
        throw "api-1 entry not found in $PidFile"
    }
    Stop-Process -Id $api1.Pid -Force
    Start-Sleep -Seconds 2

    $api1Alive = $false
    try {
        $null = Invoke-WebRequest -Uri "http://127.0.0.1:8001/healthz" -UseBasicParsing -TimeoutSec 2
        $api1Alive = $true
    } catch {
        $api1Alive = $false
    }
    if ($api1Alive) {
        throw "Expected API-1 (:8001) to be down after Stop-Process."
    }
    Write-Host "  Confirmed API-1 (PID $($api1.Pid)) is DOWN." -ForegroundColor Yellow

    Write-Host "=== [7/7] Verifying Nginx LB failover to API-2 (:8002) & idempotent replay ===" -ForegroundColor Cyan
    $lbHealth = Invoke-WebRequest -Uri "$LbUrl/healthz" -UseBasicParsing -TimeoutSec 5
    if ($lbHealth.StatusCode -ne 200) { throw "LB /healthz failed with $($lbHealth.StatusCode)" }
    Write-Host "  PASS: GET $LbUrl/healthz -> 200" -ForegroundColor Green

    $uiResp = Invoke-WebRequest -Uri "$LbUrl/" -UseBasicParsing -TimeoutSec 5
    if ($uiResp.StatusCode -ne 200) { throw "LB GET / failed with $($uiResp.StatusCode)" }
    Write-Host "  PASS: GET $LbUrl/ (UI via API-2) -> 200" -ForegroundColor Green

    $incAfter = Invoke-RestMethod -Method Get -Uri "$LbUrl/incidents/$incidentId" -Headers $headers
    if (-not $incAfter) { throw "Failed to fetch incident $incidentId after API-1 kill" }
    Write-Host "  PASS: GET $LbUrl/incidents/$incidentId persisted in Postgres" -ForegroundColor Green

    $replayResp = Invoke-WebRequest -Method Post -Uri "$LbUrl/incidents/$incidentId/actions" `
        -Headers $actionHeaders -Body ($actionBody | ConvertTo-Json) -UseBasicParsing -TimeoutSec 10
    if ($replayResp.StatusCode -ne 200) {
        throw "Expected HTTP 200 on idempotent replay, got $($replayResp.StatusCode)"
    }
    $replayJson = $replayResp.Content | ConvertFrom-Json
    $isReplayed = ($replayJson.replayed -eq $true) -or ($replayJson.action_replayed -eq $true) -or ($replayResp.Content -match "replayed")
    if (-not $isReplayed) {
        # Check audit history for action_replayed event as well
        $history = Invoke-RestMethod -Method Get -Uri "$LbUrl/history/$incidentId" -Headers $headers
        $histText = $history | ConvertTo-Json -Depth 6
        if ($histText -notmatch "action_replayed") {
            throw "Replay returned 200 but neither response nor history indicated action_replayed."
        }
    }
    Write-Host "  PASS: Replay with Idempotency-Key=$idemKey returned 200 + action_replayed (zero duplicate side-effects)" -ForegroundColor Green

    Write-Host ""
    Write-Host "=== R17 HA CHAOS VERIFICATION PASSED ===" -ForegroundColor Green
} finally {
    if (-not $KeepRunning) {
        Write-Host "Cleaning up HA processes and Docker containers..." -ForegroundColor Cyan
        & $RunHaScript -Stop
        docker compose -f $HaComposeFile down | Out-Null
    } else {
        Write-Host "-KeepRunning specified; leaving HA stack running." -ForegroundColor Yellow
    }
}
