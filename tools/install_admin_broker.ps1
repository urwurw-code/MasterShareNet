# Registers and starts the optional high-integrity admin helper for restricted
# environments where a custom EXE always runs with Low integrity and UAC does
# not raise it. Run from an elevated PowerShell:
#   powershell -ExecutionPolicy Bypass -File tools\install_admin_broker.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root 'tools\start_admin_broker.ps1'
if (-not (Test-Path -LiteralPath $script)) { throw 'tools\start_admin_broker.ps1 not found' }
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument ('-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $script + '"') `
    -WorkingDirectory $root
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'MastrNetAdminBroker' -Action $action `
    -Principal $principal -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName 'MastrNetAdminBroker'
Write-Host 'Scheduled task MastrNetAdminBroker registered and started.'
