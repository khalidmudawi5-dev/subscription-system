Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
q = Chr(34)
cmd = "cmd.exe /d /c " & q & q & folder & "\start_ds_background.cmd" & q & q
shell.Run cmd, 0, False
