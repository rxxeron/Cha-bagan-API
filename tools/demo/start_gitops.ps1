# Mode D, terminal 2: the Argo CD-style GitOps controller on :9108 (self-heal off so a bad deploy stays visible).
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$mesh = Join-Path $root 'kolapata-pay'
. (Join-Path $PSScriptRoot '_env.ps1') (Join-Path $mesh '.env')
$env:GITOPS_SELF_HEAL = 'false'
$env:PYTHONPATH = $mesh
Set-Location $mesh
& (Join-Path $root '.venv\Scripts\python.exe') -m kolapata_pay.gitops_sync
