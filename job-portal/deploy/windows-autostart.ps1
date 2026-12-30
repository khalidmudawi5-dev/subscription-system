# Registers two scheduled tasks that run at boot, with no time limit and automatic restart.
param([switch]$Remove)
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$tasks = @{ 'JobPortal-Web' = 'app.py'; 'JobPortal-Worker' = 'worker.py' }
foreach ($name in $tasks.Keys) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $name
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
    }
    if ($Remove) { Write-Host "Removed $name"; continue }
    if (-not (Test-Path $python)) { throw 'Run INSTALL_PORTAL.bat first.' }
    $action = New-ScheduledTaskAction -Execute $python -Argument $tasks[$name] -WorkingDirectory $root
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
    $who = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Limited
    Register-ScheduledTask -TaskName $name -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) -Settings $settings -Principal $who | Out-Null
    Start-ScheduledTask -TaskName $name
    Write-Host "Started $name"
}
