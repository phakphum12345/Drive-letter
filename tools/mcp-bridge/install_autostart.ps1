$script = Join-Path $PSScriptRoot 'start_adapter.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
Register-ScheduledTask -TaskName 'PhakphumAdapter' -Action $action -Trigger $trigger -Force | Out-Null
Write-Host 'autostart installed: PhakphumAdapter runs at logon'
