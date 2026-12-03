# Started every 20 min by the Windows task "GTA6 clip machine watchdog" (gta task install): one health check.
# Healthy = no Claude call. See gta/watchdog.py.
$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$log = Join-Path $PSScriptRoot "logs\watchdog.out.log"
& $py -m gta watchdog *>> $log
