@echo off
rem Runs the GTA 6 clip machine with the project's own Python: gta <command> (gta help)
"%~dp0.venv\Scripts\python.exe" -m gta %*
