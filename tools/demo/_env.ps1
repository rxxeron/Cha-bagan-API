# Load KEY=VALUE lines from a .env file into this process (values never printed).
param([string]$Path)
if (Test-Path $Path) {
  Get-Content $Path | Where-Object { $_ -match '^[A-Za-z_][A-Za-z0-9_]*=' } | ForEach-Object {
    $k, $v = $_ -split '=', 2
    [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process')
  }
}
