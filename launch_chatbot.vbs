Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonwExe = baseDir & "\.venv\Scripts\pythonw.exe"
serverScript = baseDir & "\server.py"
url = "http://127.0.0.1:8000"

Function HttpGetText(checkUrl)
    On Error Resume Next
    Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
    http.setTimeouts 400, 400, 400, 400
    http.Open "GET", checkUrl, False
    http.Send
    If Err.Number = 0 And http.Status = 200 Then
        HttpGetText = http.responseText
    Else
        HttpGetText = ""
    End If
    On Error GoTo 0
End Function

Sub HttpPost(postUrl)
    On Error Resume Next
    Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
    http.setTimeouts 500, 500, 500, 500
    http.Open "POST", postUrl, False
    http.Send
    On Error GoTo 0
End Sub

statusBody = HttpGetText(url & "/api/status")
If statusBody <> "" Then
    If InStr(statusBody, """stale"":true") > 0 Or InStr(statusBody, """stale"":") = 0 Then
        HttpPost url & "/api/shutdown"
        WScript.Sleep 700
        statusBody = ""
    End If
End If

If statusBody = "" Then
    shell.CurrentDirectory = baseDir
    shell.Run """" & pythonwExe & """ """ & serverScript & """", 0, False
    For i = 1 To 30
        WScript.Sleep 300
        statusBody = HttpGetText(url & "/api/status")
        If statusBody <> "" Then Exit For
    Next
End If

If statusBody <> "" Then
    shell.Run url, 1, False
Else
    MsgBox "Could not start the chatbot server. Check .chatbot.log in " & baseDir, vbExclamation, "Power BI Chatbot"
End If
