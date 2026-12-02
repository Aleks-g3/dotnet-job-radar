# Rejestruje codzienne uruchomienie radaru w Harmonogramie zadań Windows.
# Użycie: powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 [-Time 08:00]
param(
    [string]$Time = "08:00",
    [string]$TaskName = "DotNetJobRadar"
)
$ErrorActionPreference = "Stop"
$runner = Join-Path $PSScriptRoot "run_daily.ps1"
if (-not (Test-Path $runner)) { throw "Brak pliku $runner" }

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$runner`""
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Codzienny skan ofert .NET (radar), raport HTML i digest e-mail." `
    -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Output "Zarejestrowano zadanie '$TaskName' o $Time (stan: $($task.State))."
Write-Output "Następne uruchomienie: $($info.NextRunTime)"
