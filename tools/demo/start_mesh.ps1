# Mode D, terminal 1: the 8 Kolapata Pay services on :9100-9107.
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$mesh = Join-Path $root 'kolapata-pay'
. (Join-Path $PSScriptRoot '_env.ps1') (Join-Path $mesh '.env')
if (-not $env:GITHUB_TOKEN) { $env:GITHUB_TOKEN = (gh auth token) }
$env:PYTHONPATH = $mesh
Set-Location $mesh
& (Join-Path $root '.venv\Scripts\python.exe') -m kolapata_pay.launch_mesh
