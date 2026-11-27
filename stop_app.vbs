Set WshShell = CreateObject("WScript.Shell")
psCmd = "powershell -NoProfile -ExecutionPolicy Bypass -Command ""Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match '(?i)(main|webview_app|gui_app)\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"""
WshShell.Run psCmd, 0, True
MsgBox "Đã tắt hệ thống giám sát HealthGuard AI thành công!", 64, "HealthGuard AI"
