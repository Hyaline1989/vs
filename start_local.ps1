$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = '1'
& "$PSScriptRoot\.venv-local\Scripts\python.exe" "$PSScriptRoot\run_local.py"
