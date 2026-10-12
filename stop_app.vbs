Set WshShell = CreateObject("WScript.Shell")
WshShell.Run "taskkill /F /IM pythonw.exe /IM python.exe", 0, True
MsgBox "Đã tắt toàn bộ hệ thống giám sát AI thành công!", 64, "HealthGuard AI"
