@echo off
chcp 65001 >nul
rem Huy lich tu lay gia hang ngay da dat bang dat-lich.bat
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Unregister-ScheduledTask -TaskName 'DeltaForce Market - lay gia' -Confirm:$false -ErrorAction SilentlyContinue; Write-Host 'Da huy lich.'"
pause
