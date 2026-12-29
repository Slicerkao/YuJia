param(
  [ValidateSet('mock','openai')][string]$Mode = 'mock',
  [ValidateRange(1024,65535)][int]$Port = 3012,
  [ValidateRange(1024,65535)][int]$BackendPort = 8012,
  [switch]$Production,
  [string]$PythonPath
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not $PythonPath) {
  $candidates = @((Join-Path $projectRoot '.venv\Scripts\python.exe'),(Join-Path (Split-Path -Parent $projectRoot) '.venv\Scripts\python.exe'))
  $PythonPath = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $PythonPath) { throw 'Create a Python environment and install backend/requirements.txt. See docs/V2.md.' }
$launchArgs = @('-m','backend.launch','--mode',$Mode,'--port',"$Port",'--backend-port',"$BackendPort",'--demo')
if ($Production) { $launchArgs += '--production' }
& $PythonPath @launchArgs
exit $LASTEXITCODE
