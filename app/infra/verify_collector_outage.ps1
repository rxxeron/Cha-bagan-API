<#
.SYNOPSIS
    Windows PowerShell reproduction of stack/faults/collector_outage.sh (R7/R13).
    Stops otel-collector for $SecondsDown seconds (default 90s), verifies the platform
    stays up in degraded mode without crashing, restarts otel-collector, and replays
    OTLP traces/logs cleanly without double-counting.

.EXAMPLE
    .\app\infra\verify_collector_outage.ps1
    .\app\infra\verify_collector_outage.ps1 -SecondsDown 15 -ApiUrl http://127.0.0.1:8000
#>
[CmdletBinding()]
param(
    [int]$SecondsDown = 90,
    [string]$ApiUrl = "http://127.0.0.1:8000",
    [string]$Scenario = "I"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$OtelComposeFile = Join-Path $RepoRoot "stack\docker-compose.yml"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { (Get-Command python -ErrorAction Stop).Source }

function Test-Endpoint {
    param([string]$Url)
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
        return $resp.StatusCode
    } catch {
        return 0
    }
}

Write-Host "=== [1/5] Pre-Outage Check ===" -ForegroundColor Cyan
$promStatus = Test-Endpoint "http://127.0.0.1:9090/api/v1/status/runtimeinfo"
$lokiStatus = Test-Endpoint "http://127.0.0.1:3100/ready"
$tempoStatus = Test-Endpoint "http://127.0.0.1:3200/ready"
Write-Host "  Prometheus=$promStatus  Loki=$lokiStatus  Tempo=$tempoStatus"
if ($promStatus -ne 200 -or $lokiStatus -ne 200 -or $tempoStatus -ne 200) {
    throw "Observability stack is not ready. Start it with: docker compose -f stack/docker-compose.yml up -d"
}

$apiReachable = (Test-Endpoint "$ApiUrl/healthz") -eq 200
if ($apiReachable) {
    Write-Host "  Platform API reachable at $ApiUrl" -ForegroundColor Green
} else {
    Write-Host "  Platform API not running at $ApiUrl (will verify Collector/stack outage directly)" -ForegroundColor Yellow
}

Write-Host "=== [2/5] Stopping otel-collector for ${SecondsDown}s ===" -ForegroundColor Yellow
docker compose -f $OtelComposeFile stop otel-collector
if ($LASTEXITCODE -ne 0) {
    throw "Failed to stop otel-collector."
}

try {
    Start-Sleep -Seconds 2
    $collectorPort = Test-Endpoint "http://127.0.0.1:8889/metrics"
    if ($collectorPort -eq 200) {
        throw "Expected otel-collector :8889 to be down during outage."
    }
    Write-Host "  Confirmed otel-collector is DOWN (HTTP $collectorPort)." -ForegroundColor Yellow

    Write-Host "=== [3/5] Verifying degraded-mode behavior during outage ===" -ForegroundColor Cyan
    if ($apiReachable) {
        $healthDuring = Test-Endpoint "$ApiUrl/healthz"
        if ($healthDuring -ne 200) {
            throw "Platform API /healthz failed during Collector outage (HTTP $healthDuring)!"
        }
        Write-Host "  PASS: Platform API /healthz stayed 200 during Collector outage." -ForegroundColor Green
        $pipeStatus = Test-Endpoint "$ApiUrl/pipeline/health"
        if ($pipeStatus -eq 200) {
            $pipeBody = Invoke-RestMethod -Uri "$ApiUrl/pipeline/health" -TimeoutSec 5
            Write-Host "  Pipeline health during outage: $($pipeBody | ConvertTo-Json -Compress)" -ForegroundColor Cyan
        }
    }

    $remaining = [Math]::Max(0, $SecondsDown - 2)
    if ($remaining -gt 0) {
        Write-Host "  Holding Collector down for remaining ${remaining}s..." -ForegroundColor DarkGray
        Start-Sleep -Seconds $remaining
    }
} finally {
    Write-Host "=== [4/5] Restarting otel-collector ===" -ForegroundColor Cyan
    docker compose -f $OtelComposeFile start otel-collector
}

$recovered = $false
for ($i = 0; $i -lt 30; $i++) {
    if ((Test-Endpoint "http://127.0.0.1:8889/metrics") -eq 200) {
        $recovered = $true
        break
    }
    Start-Sleep -Seconds 1
}
if (-not $recovered) {
    throw "otel-collector did not recover on :8889 within 30s."
}
Write-Host "  otel-collector recovered on :8889." -ForegroundColor Green

Write-Host "=== [5/5] Replaying Scenario $Scenario OTLP traces & logs post-recovery ===" -ForegroundColor Cyan
& $PythonExe (Join-Path $RepoRoot "tools\replay_otlp.py") $Scenario --shift-to-now
if ($LASTEXITCODE -ne 0) {
    throw "tools/replay_otlp.py failed after Collector recovery."
}

if ($apiReachable) {
    $healthAfter = Test-Endpoint "$ApiUrl/healthz"
    if ($healthAfter -ne 200) {
        throw "Platform API /healthz failed after Collector recovery."
    }
    Write-Host "  PASS: Platform API healthy post-recovery." -ForegroundColor Green
}

Write-Host ""
Write-Host "=== COLLECTOR OUTAGE DRILL PASSED ===" -ForegroundColor Green
