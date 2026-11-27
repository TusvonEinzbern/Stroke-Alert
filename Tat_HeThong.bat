@echo off
title Tat He Thong HealthGuard AI
color 0C
echo ========================================================
echo     DANG TAT HE THONG HEALTHGUARD AI
echo ========================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match '(?i)(main|webview_app|gui_app)\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo.
echo Da tat thanh cong tien trinh HealthGuard AI!
timeout /t 3
