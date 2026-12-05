# Mode D, terminal 3: CHA-BAGAN on :8000 watching the live mesh, model reasoning, real GitOps PRs.
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
. (Join-Path $PSScriptRoot '_env.ps1') (Join-Path $root '.env')
if (-not $env:GITHUB_TOKEN) { $env:GITHUB_TOKEN = (gh auth token) }
if (-not $env:MERGE_APPROVAL_CODE) { Write-Warning 'MERGE_APPROVAL_CODE is not set in .env; merging from the UI will be disabled.' }
$env:LIVE_WATCH_INTERVAL_SECONDS = '30'
$env:GITOPS_PROGRESS_PACE_SECONDS = '1.2'   # slow the live work log so the audience can follow each step
$env:TELEMETRY_ADAPTER = 'mesh'
$env:REMEDIATION_ADAPTER = 'gitops'
$env:REASONING_ADAPTER = 'llm'
& (Join-Path $root '.venv\Scripts\python.exe') -m uvicorn app.api.app:app --host 127.0.0.1 --port 8000
