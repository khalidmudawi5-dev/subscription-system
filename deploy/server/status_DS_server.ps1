# DS - server status: tasks, local health, public HTTPS + certificate, last backup, last logs.
# Run through status_DS_server.bat (it loads settings.cmd first).
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$port = if ($env:APP_PORT) { $env:APP_PORT } else { '5088' }
$public = ($env:APP_PUBLIC_URL + '').TrimEnd('/')

function Show($label, $ok, $text) {
    $color = if ($ok) { 'Green' } else { 'Red' }
    Write-Host ('{0,-22} {1}' -f $label, $text) -ForegroundColor $color
}

Write-Host '=========================================================='
Write-Host (' DS server status   ' + (Get-Date -Format 'yyyy-MM-dd HH:mm'))
Write-Host '=========================================================='

foreach ($name in 'DS_Production', 'DS_DailyBackup') {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if (-not $task) { Show $name $false 'NOT INSTALLED (run install_DS_server_tasks_ADMIN.bat)'; continue }
    $info = Get-ScheduledTaskInfo -TaskName $name
    $trigger = ($task.Triggers | ForEach-Object { $_.CimClass.CimClassName -replace 'MSFT_Task', '' -replace 'Trigger', '' }) -join ','
    $ok = ($name -eq 'DS_Production' -and $task.State -eq 'Running') -or ($name -eq 'DS_DailyBackup' -and $info.LastTaskResult -in 0, 267011)
    Show $name $ok ("state={0} trigger={1} user={2} last_result={3} last_run={4}" -f $task.State, $trigger, $task.Principal.UserId, $info.LastTaskResult, $info.LastRunTime)
}

foreach ($check in @(@('Local web', "http://127.0.0.1:$port/healthz"), @('Local database', "http://127.0.0.1:$port/readyz"))) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri $check[1] -TimeoutSec 5
        Show $check[0] ($r.StatusCode -eq 200) ("HTTP {0} {1}" -f [int]$r.StatusCode, $r.Content)
    } catch { Show $check[0] $false ("FAILED: " + $_.Exception.Message) }
}

if ($public) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri "$public/healthz" -TimeoutSec 10
        Show 'Public HTTPS' ($r.StatusCode -eq 200) ("HTTP {0} {1}/healthz" -f [int]$r.StatusCode, $public)
    } catch { Show 'Public HTTPS' $false ("FAILED: $public/healthz - " + $_.Exception.Message) }
    if ($public.StartsWith('https://')) {
        try {
            $req = [Net.HttpWebRequest]::Create("$public/healthz")
            $req.Timeout = 10000
            try { $req.GetResponse().Close() } catch {}
            $cert = $req.ServicePoint.Certificate
            if ($cert) {
                $expires = [datetime]::Parse($cert.GetExpirationDateString())
                $days = [int]($expires - (Get-Date)).TotalDays
                Show 'Certificate' ($days -ge 14) ("expires {0:yyyy-MM-dd} ({1} days) - {2}" -f $expires, $days, $cert.Issuer)
            } else { Show 'Certificate' $false 'could not read the certificate' }
        } catch { Show 'Certificate' $false $_.Exception.Message }
    }
} else {
    Show 'Public HTTPS' $false 'APP_PUBLIC_URL is empty in settings.cmd'
}

$backupLog = Join-Path $root 'data\logs\ds_backup.log'
if (Test-Path $backupLog) {
    $last = Get-Content $backupLog -Tail 200 | Where-Object { $_ -match 'daily backup finished' } | Select-Object -Last 1
    if ($last) { Show 'Last backup' ($last -match ' OK$') $last } else { Show 'Last backup' $false 'no finished backup in the log yet' }
} else { Show 'Last backup' $false 'no backup has run yet' }

Write-Host ''
Write-Host '--- Last DS log lines (data\logs\ds_background.log) ---'
$log = Join-Path $root 'data\logs\ds_background.log'
if (Test-Path $log) { Get-Content $log -Tail 15 } else { Write-Host 'No log yet.' }
