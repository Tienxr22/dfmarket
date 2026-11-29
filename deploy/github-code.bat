@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0github.ps1" -Viec code -Kho "%~1"
pause
