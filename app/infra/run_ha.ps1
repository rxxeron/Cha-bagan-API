<#
.SYNOPSIS
    Launch CHA-BAGAN OPS AI in R17 High-Availability (HA) mode:
    - Shared PostgreSQL 16 + Nginx load balancer (:8080) via docker-compose.ha.yml
    - API instance 1 on :8001
    - API instance 2 on :8002
    - Separate outbox/remediation worker (python -m app.api.worker)

.EXAMPLE
    .\app\infra\run_ha.ps1
    .\app\infra\run_ha.ps1 -WithOtelStack
    .\app\infra\run_ha.ps1 -Stop
#>
[CmdletBinding()]
param(
    [string]$DatabaseUrl = $env:DATABASE_URL,
    [string]$AppModule = "app.api.app:app",
    [int]$Port1 = 8001,
    [int]$Port2 = 8002,
    [string]$OtelEndpoint = "http://localhost:4318",
    [switch]$SkipCompose,
    [switch]$WithOtelStack,
    [switch]$Stop
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$HaComposeFile = Join-Path $PSScriptRoot "docker-compose.ha.yml"
$OtelComposeFile = Join-Path $RepoRoot "stack\docker-compose.yml"
$DataDir = Join-Path $RepoRoot "data"
$LogDir = Join-Path $DataDir "logs"
$PidFile = Join-Path $DataDir "ha-pids.json"

function Stop-HaProcesses {
    if (-not (Test-Path $PidFile)) {
        Write-Host "No PID file found at $PidFile. Nothing to stop." -ForegroundColor Yellow
        return
    }

    $entries = Get-Content $PidFile -Raw | ConvertFrom-Json
    foreach ($entry in $entries) {
        $proc = Get-Process -Id $entry.Pid -ErrorAction SilentlyContinue
        if ($null -ne $proc) {
            Write-Host "Stopping $($entry.Name) (PID $($entry.Pid))..." -ForegroundColor Cyan
            Stop-Process -Id $entry.Pid -Force -ErrorAction SilentlyContinue
        } else {
            Write-Host "$($entry.Name) (PID $($entry.Pid)) is not running." -ForegroundColor DarkGray
        }
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host "HA Python processes stopped. To stop Docker containers run:" -ForegroundColor Green
    Write-Host "  docker compose -f app/infra/docker-compose.ha.yml down"
}

if ($Stop) {
    Stop-HaProcesses
    exit 0
}

# Resolve Python interpreter (prefer repo .venv if present)
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (Test-Path $VenvPython) {
    $PythonExe = $VenvPython
} else {
    $PythonExe = (Get-Command python -ErrorAction Stop).Source
}

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

# 1. Start HA Docker infrastructure (Postgres + Nginx LB)
if (-not $SkipCompose) {
    Write-Host "Starting Postgres + Nginx LB via $HaComposeFile..." -ForegroundColor Cyan
    docker compose -f $HaComposeFile up -d
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start docker-compose.ha.yml"
    }

    Write-Host "Waiting for chabagan-postgres to become healthy..." -ForegroundColor Cyan
    $healthy = $false
    for ($i = 0; $i -lt 30; $i++) {
        $status = docker inspect --format "{{.State.Health.Status}}" chabagan-postgres 2>$null
        if ($status -eq "healthy") {
            $healthy = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $healthy) {
        throw "PostgreSQL container did not report healthy within 30 seconds."
    }
    Write-Host "PostgreSQL is healthy." -ForegroundColor Green
}

# 2. Optionally start the organizer OTel + Prometheus + Loki + Tempo + Grafana stack
if ($WithOtelStack) {
    Write-Host "Starting observability stack via $OtelComposeFile..." -ForegroundColor Cyan
    docker compose -f $OtelComposeFile up -d
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start stack/docker-compose.yml"
    }
}

# 3. Stop any stale HA processes tracked from a previous run
if (Test-Path $PidFile) {
    Write-Host "Stopping previously tracked HA processes..." -ForegroundColor Yellow
    Stop-HaProcesses
}

function Start-HaChild {
    param(
        [string]$Name,
        [string]$InstanceId,
        [string[]]$Arguments
    )

    $stdoutLog = Join-Path $LogDir "$Name.out.log"
    $stderrLog = Join-Path $LogDir "$Name.err.log"

    $env:DATABASE_URL = $DatabaseUrl
    $env:OTEL_EXPORTER_OTLP_ENDPOINT = $OtelEndpoint
    $env:INSTANCE_ID = $InstanceId
    $env:PYTHONPATH = $RepoRoot

    $proc = Start-Process -FilePath $PythonExe `
        -ArgumentList $Arguments `
        -WorkingDirectory $RepoRoot `
        -RedirectStandardOutput $stdoutLog `
        -RedirectStandardError $stderrLog `
        -PassThru `
        -WindowStyle Hidden

    Write-Host ("Started {0,-10} PID={1,-7} logs={2}" -f $Name, $proc.Id, $stdoutLog) -ForegroundColor Green
    return [PSCustomObject]@{
        Name       = $Name
        InstanceId = $InstanceId
        Pid        = $proc.Id
        StdoutLog  = $stdoutLog
        StderrLog  = $stderrLog
    }
}

Write-Host "Launching HA API instances and worker using $PythonExe..." -ForegroundColor Cyan
$api1Proc = Start-HaChild -Name "api-1" -InstanceId "api-1" -Arguments @("-m", "uvicorn", $AppModule, "--host", "0.0.0.0", "--port", "$Port1")
# Wait briefly for api-1 to initialize DB schema before starting api-2 and worker-1
for ($i = 0; $i -lt 15; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port1/healthz" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) { break }
    } catch { Start-Sleep -Seconds 1 }
}
$started = @(
    $api1Proc
    Start-HaChild -Name "api-2" -InstanceId "api-2" -Arguments @("-m", "uvicorn", $AppModule, "--host", "0.0.0.0", "--port", "$Port2")
    Start-HaChild -Name "worker-1" -InstanceId "worker-1" -Arguments @("-m", "app.api.worker")
)

$started | ConvertTo-Json -Depth 3 | Set-Content -Path $PidFile -Encoding UTF8

Write-Host ""
Write-Host "=== CHA-BAGAN OPS AI — HA Mode Ready ===" -ForegroundColor Cyan
Write-Host "  Nginx LB:     http://localhost:8080  (health: http://localhost:8080/healthz)"
Write-Host "  API-1:        http://localhost:$Port1"
Write-Host "  API-2:        http://localhost:$Port2"
Write-Host "  Database URL: $DatabaseUrl"
Write-Host "  PID manifest: $PidFile"
if ($WithOtelStack) {
    Write-Host "  Grafana:      http://localhost:3000"
    Write-Host "  Prometheus:   http://localhost:9090"
}
Write-Host ""
Write-Host "Failover test: Stop-Process -Id $($started[0].Pid) -Force; curl http://localhost:8080/incidents" -ForegroundColor Yellow
Write-Host "Stop all:      .\app\infra\run_ha.ps1 -Stop" -ForegroundColor Yellow
