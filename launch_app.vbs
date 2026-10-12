Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "D:\ASD"

' 1. Khởi động AI Server ngầm độc lập hoàn toàn bằng WMI (tách rời 100% khỏi terminal/Antigravity)
Set objWMIService = GetObject("winmgmts:\\.\root\cimv2:Win32_Process")
cmdLine = """D:\ASD\.venv\Scripts\pythonw.exe"" ""D:\ASD\main.py"" --dashboard --no-display"
objWMIService.Create cmdLine, "D:\ASD", Null, intProcessID

' 2. Chờ thông minh: Kiểm tra khi nào cổng 5000 sẵn sàng (tối đa 25 giây)
Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
serverReady = False

For i = 1 To 25
    WScript.Sleep 1000
    On Error Resume Next
    http.open "GET", "http://localhost:5000/api/status", False
    http.send
    If Err.Number = 0 Then
        If http.status = 200 Then
            serverReady = True
            Exit For
        End If
    End If
    On Error Goto 0
Next

' 3. Mở giao diện App bằng Microsoft Edge ở chế độ cửa sổ độc lập (App Mode)
WshShell.Run "msedge --app=http://localhost:5000", 1, False
