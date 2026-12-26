. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $changed = @()
    $warnings = @()

    # Enable only built-in Network Discovery rules that belong exclusively to Private.
    $rules = @(Get-NetFirewallRule -Group '@FirewallAPI.dll,-32752' -ErrorAction Stop | Where-Object {
        ([int]$_.Profile -eq 2) -and ([string]$_.Enabled -ne 'True')
    })
    if ($rules.Count -gt 0) {
        Enable-NetFirewallRule -Name @($rules | ForEach-Object { $_.Name }) -ErrorAction Stop
        $changed += ("firewall_discovery_rules:" + $rules.Count)
    }

    foreach ($name in @('FDResPub', 'fdPHost', 'SSDPSRV', 'upnphost')) {
        $svc = Get-Service -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $svc) {
            $warnings += ("Service " + $name + " is not installed.")
            continue
        }
        try {
            if ([string]$svc.StartType -eq 'Disabled') {
                Set-Service -Name $name -StartupType Manual -ErrorAction Stop
                $changed += ("service_starttype:" + $name)
            }
            if ([string]$svc.Status -ne 'Running') {
                Start-Service -Name $name -ErrorAction Stop
                $changed += ("service_started:" + $name)
            }
        } catch {
            $warnings += ("Could not start " + $name + ": " + [string]$_.Exception.Message)
        }
    }

    Write-JsonResult -Data @{
        changed = $changed
        warnings = $warnings
        smb1_untouched = $true
        firewall_scope = 'Private'
    }
} catch {
    Write-JsonError -ErrorRecord $_
}
