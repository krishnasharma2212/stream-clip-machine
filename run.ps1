# Started by the Windows task "GTA6 clip machine" (gta task install): keeps `gta run` alive.
# The task fires at logon and every 10 minutes; if the supervisor is already running, gta exits at once.
$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$log = Join-Path $PSScriptRoot "logs\run.out.log"
& $py -m gta run *>> $log
