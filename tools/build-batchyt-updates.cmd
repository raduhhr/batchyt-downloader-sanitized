@echo off
setlocal

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-batchyt-updates.ps1" %*
exit /b %ERRORLEVEL%
