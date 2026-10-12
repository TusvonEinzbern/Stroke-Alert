Set WshShell = CreateObject("WScript.Shell")
strDesktop = WshShell.SpecialFolders("Desktop")

' 1. Shortcut Khởi động App Chính
Set oShellLink = WshShell.CreateShortcut(strDesktop & "\HealthGuard AI.lnk")
oShellLink.TargetPath = "wscript.exe"
oShellLink.Arguments = """D:\ASD\launch_app.vbs"""
oShellLink.WindowStyle = 1
oShellLink.IconLocation = "D:\ASD\static\icon.ico"
oShellLink.WorkingDirectory = "D:\ASD"
oShellLink.Save

' 2. Giữ nguyên shortcut Người Bất An
Set oShellLink2 = WshShell.CreateShortcut(strDesktop & "\Du An Nguoi Bat An.lnk")
oShellLink2.TargetPath = "wscript.exe"
oShellLink2.Arguments = """D:\ASD\launch_app.vbs"""
oShellLink2.WindowStyle = 1
oShellLink2.IconLocation = "D:\ASD\static\icon.ico"
oShellLink2.WorkingDirectory = "D:\ASD"
oShellLink2.Save

' 3. Shortcut Tắt App nhanh
Set oShellLink3 = WshShell.CreateShortcut(strDesktop & "\Tat He Thong AI.lnk")
oShellLink3.TargetPath = "wscript.exe"
oShellLink3.Arguments = """D:\ASD\stop_app.vbs"""
oShellLink3.WindowStyle = 1
oShellLink3.IconLocation = "D:\ASD\static\icon.ico"
oShellLink3.WorkingDirectory = "D:\ASD"
oShellLink3.Save

WScript.Echo "Da tao xong toan bo Shortcut doc lap tren Desktop!"
