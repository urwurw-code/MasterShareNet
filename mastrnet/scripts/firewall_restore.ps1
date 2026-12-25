. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $changed = @()
    $warnings = @()

    # Built-in Windows firewall rules: restore only the recorded enabled state.
    foreach ($saved in @($payload.group_rules)) {
        $name = [string]$saved.name
        if ([string]::IsNullOrWhiteSpace($name)) { continue }
        $rule = Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $rule) {
            $warnings += ("Built-in firewall rule not found: " + $name)
            continue
        }
        $want = [bool]$saved.enabled
        $isEnabled = ([string]$rule.Enabled -eq 'True')
        if ($want -and (-not $isEnabled)) {
            Enable-NetFirewallRule -Name $name -ErrorAction Stop
            $changed += ("rule_enabled:" + $name)
        } elseif ((-not $want) -and $isEnabled) {
            Disable-NetFirewallRule -Name $name -ErrorAction Stop
            $changed += ("rule_disabled:" + $name)
        }
    }

    # Program-owned rules are fully recreated from the backup definitions.
    foreach ($rule in @(Get-NetFirewallRule -Name 'MastrNet-*' -ErrorAction SilentlyContinue)) {
        Remove-NetFirewallRule -Name $rule.Name -ErrorAction Stop
        $changed += ("own_rule_removed:" + [string]$rule.Name)
    }
    foreach ($saved in @($payload.own_rules)) {
        $name = [string]$saved.name
        if ([string]::IsNullOrWhiteSpace($name) -or (-not $name.StartsWith('MastrNet-'))) {
            $warnings += ("Unsupported own rule name skipped: " + $name)
            continue
        }
        $definition = $null
        if ($payload.definitions.PSObject.Properties.Name -contains $name) {
            $definition = $payload.definitions.$name
        }
        if (-not $definition) {
            $warnings += ("No definition for own rule: " + $name)
            continue
        }
        $params = @{
            Name = $name
            DisplayName = [string]$definition.display_name
            Description = [string]$definition.description
            Direction = [string]$definition.direction
            Action = [string]$definition.action
            Protocol = [string]$definition.protocol
            LocalPort = [string]$definition.local_port
            RemoteAddress = [string]$definition.remote_address
            Profile = [string]$definition.profile
            Enabled = [bool]$saved.enabled
            ErrorAction = 'Stop'
        }
        $null = New-NetFirewallRule @params
        $changed += ("own_rule_restored:" + $name)
    }

    Write-JsonResult -Data @{ changed = $changed; warnings = $warnings }
} catch {
    Write-JsonError -ErrorRecord $_
}
