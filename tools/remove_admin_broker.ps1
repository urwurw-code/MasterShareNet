$ErrorActionPreference = 'SilentlyContinue'
Unregister-ScheduledTask -TaskName 'MastrNetAdminBroker' -Confirm:$false
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*admin_broker.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Host 'Scheduled task MastrNetAdminBroker removed and helper stopped.'
