@echo off
chcp 65001 >nul
rem Tai app len may chu Oracle Cloud va cai dat. Xem HUONG-DAN-ORACLE.md
rem Vi du lan dau:      tai-len.bat 140.238.12.34 C:\Users\Tien\Downloads\ssh-key-2026.key
rem Cap nhat code sau:  chay lai y nhu tren (du lieu tren may chu duoc giu nguyen)
rem Ghi de du lieu:     tai-len.bat 140.238.12.34 C:\...\ssh-key.key -GhiDeDuLieu
if "%~2"=="" (
  echo Cach dung: tai-len.bat ^<IP may chu^> ^<file khoa SSH .key^> [-GhiDeDuLieu]
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tai-len.ps1" -Ip %1 -Key "%~2" %3
pause
