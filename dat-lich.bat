@echo off
chcp 65001 >nul
rem Dat Windows tu lay gia MOI GIO (bat dau tu 06:00). Doi gio bat dau: dat-lich.bat 07:00
rem Moi lan: gia moi cua moi vat pham + lich su tung gio cua dan, do che tao, mon yeu thich. Sao luu 1 ban moi ngay.
rem Chay an bang pyw, nhat ky o lay-du-lieu.log. May tat dung gio thi chay bu khi bat lai; lan truoc chua xong thi bo qua.
set "GIO=%~1"
if "%GIO%"=="" set "GIO=06:00"
set "DIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d = $env:DIR.TrimEnd('\');" ^
  "$py = (Get-Command pyw, pythonw -ErrorAction SilentlyContinue | Select-Object -First 1).Source;" ^
  "if (-not $py) { Write-Host 'Khong tim thay pyw/pythonw - hay cai Python tu python.org'; exit 1 };" ^
  "$a = New-ScheduledTaskAction -Execute $py -Argument ('\"' + $d + '\dfloadout.py\" --log \"' + $d + '\lay-du-lieu.log\"') -WorkingDirectory $d;" ^
  "$t = New-ScheduledTaskTrigger -Once -At $env:GIO -RepetitionInterval (New-TimeSpan -Hours 1);" ^
  "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 50);" ^
  "Register-ScheduledTask -TaskName 'DeltaForce Market - lay gia' -Action $a -Trigger $t -Settings $s -Force | Out-Null;" ^
  "Write-Host ('Da dat lich: moi gio, bat dau tu ' + $env:GIO + '. Xem ket qua trong lay-du-lieu.log')"
pause
