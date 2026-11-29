@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Lay gia moi nhat tu dfloadout.gg vao market.db. Them tham so de lam viec khac, vi du:
rem   lay-du-lieu.bat theo-doi 37260500001
py dfloadout.py --log lay-du-lieu.log %*
pause
