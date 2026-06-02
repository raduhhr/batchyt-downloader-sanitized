@echo off
setlocal
powershell.exe -ExecutionPolicy Bypass -File "%~dp0docker-up.ps1" %*
