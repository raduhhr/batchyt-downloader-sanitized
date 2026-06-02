@echo off
setlocal
powershell.exe -ExecutionPolicy Bypass -File "%~dp0sync-brave-cookies.ps1" %*
