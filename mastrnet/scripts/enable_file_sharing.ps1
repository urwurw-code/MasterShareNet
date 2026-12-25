. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $changed = @()
    $warnings = @()

    $sc = Get-SmbServerConfiguration -ErrorAction Stop
    if (-not $sc.EnableSMB2Protocol) {
        Set-SmbServerConfiguration -EnableSMB2Protocol $true -Force -ErrorAction Stop
        $changed += 'smb2_enabled'
    }
    if ($sc.EnableSMB1Protocol) {
        # The program never enables or disables SMBv1 implicitly. This is only a warning.
        $warnings += 'SMBv1 is currently enabled. The program does not change it automatically.'
    }

    foreach ($name in @('LanmanServer', 'LanmanWorkstation')) {
        $svc = Get-Service -Name $name -ErrorAction Stop | Select-Object -First 1
        if ([string]$svc.StartType -ne 'Automatic') {
            Set-Service -Name $name -StartupType Automatic -ErrorAction Stop
            $changed += ("service_starttype:" + $name)
        }
        if ([string]$svc.Status -ne 'Running') {
            Start-Service -Name $name -ErrorAction Stop
            $changed += ("service_started:" + $name)
        }
    }

    $ruleName = 'MastrNet-SMB-TCP445-In'
    $rule = Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $rule) {
        $null = New-NetFirewallRule `
            -Name $ruleName `
            -DisplayName 'MastrNet: SMB (TCP 445, local subnet)' `
            -Description 'Allows inbound SMB connections from the local subnet on private networks only.' `
            -Direction Inbound `
            -Action Allow `
            -Protocol TCP `
            -LocalPort 445 `
            -RemoteAddress LocalSubnet `
            -Profile Private `
            -Enabled True `
            -ErrorAction Stop
        $changed += 'firewall_own_rule_created'
    } else {
        if ([string]$rule.Enabled -ne 'True') {
            Enable-NetFirewallRule -Name $ruleName -ErrorAction Stop
            $changed += 'firewall_own_rule_enabled'
        }
        # Keep the own rule restricted to the local subnet and Private profile.
        Set-NetFirewallRule -Name $ruleName -Profile Private -Direction Inbound -Action Allow -Enabled True -ErrorAction Stop
        $addressFilter = Get-NetFirewallAddressFilter -AssociatedNetFirewallRule $rule -ErrorAction SilentlyContinue
        if ($addressFilter -and ([string]$addressFilter.RemoteAddress -notmatch 'LocalSubnet')) {
            Set-NetFirewallAddressFilter -AssociatedNetFirewallRule $rule -RemoteAddress LocalSubnet -ErrorAction SilentlyContinue
        }
    }

    $groupRules = @(Get-NetFirewallRule -Group '@FirewallAPI.dll,-28502' -ErrorAction Stop | Where-Object {
        ([int]$_.Profile -eq 2) -and ([string]$_.Enabled -ne 'True')
    })
    if ($groupRules.Count -gt 0) {
        Enable-NetFirewallRule -Name @($groupRules | ForEach-Object { $_.Name }) -ErrorAction Stop
        $changed += ("firewall_file_sharing_rules:" + $groupRules.Count)
    }

    Write-JsonResult -Data @{
        changed = $changed
        warnings = $warnings
        enable_smb2 = $true
        firewall_scope = 'Private'
    }
} catch {
    Write-JsonError -ErrorRecord $_
}
