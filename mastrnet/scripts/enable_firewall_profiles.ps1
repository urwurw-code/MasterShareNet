. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $changed = @()
    foreach ($profile in @(Get-NetFirewallProfile -ErrorAction Stop)) {
        $name = [string]$profile.Name
        if (@('Domain', 'Private', 'Public') -notcontains $name) { continue }
        if ([string]$profile.Enabled -ne 'True') {
            Set-NetFirewallProfile -Profile $name -Enabled True -ErrorAction Stop
            $changed += ("firewall_profile_enabled:" + $name)
        }
    }
    Write-JsonResult -Data @{ changed = $changed; warnings = @() }
} catch {
    Write-JsonError -ErrorRecord $_
}
