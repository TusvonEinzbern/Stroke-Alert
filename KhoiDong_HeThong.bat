@echo off
title HealthGuard AI - Giam Sat Y Te
color 0A
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

echo ========================================================
echo     HEALTHGUARD AI - HE THONG GIAM SAT VA PHAT HIEN DOT QUY
echo ========================================================
echo.
echo [1/2] Dang khoi dong AI Server ngam...
start "" wscript.exe "%~dp0launch_app.vbs"

echo [2/2] Da khoi chay thanh cong! Giao dien se tu dong mo len.
echo.
echo Ban co the dong cua so nay bat cu luc nao.
timeout /t 5
