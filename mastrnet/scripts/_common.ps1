# Common helpers for MastrNet PowerShell scripts.
# This file is ASCII-only for compatibility with Windows PowerShell 5.1.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = [Console]::OutputEncoding
} catch {
    # Output redirection may be unavailable in unusual hosts; JSON is ASCII-safe
    # for keys, and values are written as UTF-8 where possible.
}

function Read-JsonPayload {
    $raw = [Console]::In.ReadToEnd()
    if ([string]::IsNullOrWhiteSpace($raw)) { return @{} }
    return ($raw | ConvertFrom-Json)
}

function Write-JsonResult {
    param($Data)
    @{ ok = $true; data = $Data } | ConvertTo-Json -Depth 20 -Compress
}

function Write-JsonError {
    param($ErrorRecord)
    $ex = $ErrorRecord.Exception
    @{
        ok = $false
        error = @{
            message = [string]$ex.Message
            type = [string]$ex.GetType().FullName
        }
    } | ConvertTo-Json -Depth 6 -Compress
}

function Get-FirewallInspection {
    $groups = @('@FirewallAPI.dll,-28502', '@FirewallAPI.dll,-32752')
    $groupRules = @()
    $ownRules = @()
    $profiles = @()
    try {
        foreach ($profile in @(Get-NetFirewallProfile -ErrorAction SilentlyContinue)) {
            $profiles += @{
                name = [string]$profile.Name
                enabled = ([string]$profile.Enabled -eq 'True')
            }
        }
        $raw = @(Get-NetFirewallRule -Group $groups -ErrorAction SilentlyContinue)
        foreach ($r in $raw) {
            # Only rules that apply exclusively to the Private profile.
            if (([int]$r.Profile) -eq 2) {
                $groupRules += @{
                    name = [string]$r.Name
                    display_name = [string]$r.DisplayName
                    group = [string]$r.Group
                    enabled = ([string]$r.Enabled -eq 'True')
                    direction = [string]$r.Direction
                }
            }
        }
        foreach ($r in @(Get-NetFirewallRule -Name 'MastrNet-*' -ErrorAction SilentlyContinue)) {
            $ownRules += @{
                name = [string]$r.Name
                display_name = [string]$r.DisplayName
                enabled = ([string]$r.Enabled -eq 'True')
                profile = [string]$r.Profile
                direction = [string]$r.Direction
            }
        }
        return @{ available = $true; group_rules = $groupRules; own_rules = $ownRules; profiles = $profiles; error = '' }
    } catch {
        return @{
            available = $false
            group_rules = @()
            own_rules = @()
            profiles = $profiles
            error = [string]$_.Exception.Message
        }
    }
}

function Get-Inspection {
    $configs = @()
    $allConfigs = @(Get-NetIPConfiguration -ErrorAction SilentlyContinue | Where-Object { $_.IPv4Address })
    $configs = @($allConfigs | Where-Object {
        $adapter = $_.NetAdapter
        ($adapter -and ([string]$adapter.Status -eq 'Up'))
    })
    $routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -AddressFamily IPv4 -ErrorAction SilentlyContinue)
    $routeCandidate = @($routes | Sort-Object @{ Expression = { [int]$_.RouteMetric + [int]$_.InterfaceMetric } })
    $bestRoute = $null
    foreach ($route in $routeCandidate) {
        $idx = [int]$route.InterfaceIndex
        if (@($configs | Where-Object { [int]$_.InterfaceIndex -eq $idx }).Count -gt 0) {
            $bestRoute = $route
            break
        }
    }
    $primaryIndex = $null
    if ($bestRoute) {
        $primaryIndex = [int]$bestRoute.InterfaceIndex
    } elseif ($configs.Count -gt 0) {
        $primaryIndex = [int]$configs[0].InterfaceIndex
    }

    $adapters = @()
    foreach ($cfg in $configs) {
        $idx = [int]$cfg.InterfaceIndex
        $netAdapter = Get-NetAdapter -InterfaceIndex $idx -ErrorAction SilentlyContinue | Select-Object -First 1
        $ipEntries = @($cfg.IPv4Address)
        $ips = @()
        foreach ($entry in $ipEntries) {
            $text = [string]$entry.IPAddress
            if ($text -and ($ips -notcontains $text)) { $ips += $text }
        }
        foreach ($extra in @(Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue)) {
            $text = [string]$extra.IPAddress
            if ($text -and ($ips -notcontains $text)) { $ips += $text }
        }
        $primaryIp = ''
        $prefix = $null
        if ($ipEntries.Count -gt 0) {
            $primaryIp = [string]$ipEntries[0].IPAddress
            $prefix = [int]$ipEntries[0].PrefixLength
        } elseif ($ips.Count -gt 0) {
            $primaryIp = [string]$ips[0]
        }
        $gateways = @()
        foreach ($gw in @($cfg.IPv4DefaultGateway)) {
            $hop = [string]$gw.NextHop
            if ($hop) { $gateways += $hop }
        }
        $dns = @()
        foreach ($server in @(Get-DnsClientServerAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object { $_.ServerAddresses })) {
            $text = [string]$server
            if ($text) { $dns += $text }
        }
        $ipIf = Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1
        $dhcp = 'Unknown'
        if ($ipIf) { $dhcp = [string]$ipIf.Dhcp }
        $category = 'Unknown'
        $profileName = ''
        if ($cfg.NetProfile) {
            $category = [string]$cfg.NetProfile.NetworkCategory
            $profileName = [string]$cfg.NetProfile.Name
        }
        $connectivity = 'Unknown'
        if ($cfg.IPv4Connectivity) { $connectivity = [string]$cfg.IPv4Connectivity }
        $statusText = 'Unknown'
        $linkSpeed = ''
        $mac = ''
        $description = ''
        if ($netAdapter) {
            $statusText = [string]$netAdapter.Status
            $linkSpeed = [string]$netAdapter.LinkSpeed
            $mac = [string]$netAdapter.MacAddress
            $description = [string]$netAdapter.InterfaceDescription
        }
        $isPrimary = $false
        if ($null -ne $primaryIndex -and $idx -eq [int]$primaryIndex) { $isPrimary = $true }
        $adapters += @{
            name = [string]$cfg.InterfaceAlias
            description = $description
            interface_index = $idx
            mac = $mac
            status = $statusText
            link_speed = $linkSpeed
            ipv4_addresses = $ips
            ipv4 = $primaryIp
            prefix_length = $prefix
            gateways = $gateways
            dns_servers = $dns
            dhcp = $dhcp
            profile_name = $profileName
            network_category = $category
            ipv4_connectivity = $connectivity
            is_primary = $isPrimary
            is_up = ($statusText -eq 'Up')
        }
    }

    $names = @('LanmanServer', 'LanmanWorkstation', 'FDResPub', 'fdPHost', 'SSDPSRV', 'upnphost')
    $services = @{}
    foreach ($name in $names) {
        $svc = Get-Service -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($svc) {
            $services[$name] = @{
                name = $name
                display_name = [string]$svc.DisplayName
                status = [string]$svc.Status
                start_type = [string]$svc.StartType
            }
        }
    }

    $smb = @{ available = $false; error = '' }
    try {
        $sc = Get-SmbServerConfiguration -ErrorAction Stop
        $smb = @{
            available = $true
            enable_smb1 = [bool]$sc.EnableSMB1Protocol
            enable_smb2 = [bool]$sc.EnableSMB2Protocol
            require_signing = [bool]$sc.RequireSecuritySignature
            enable_signing = [bool]$sc.EnableSecuritySignature
            encrypt_data = [bool]$sc.EncryptData
            reject_unencrypted = [bool]$sc.RejectUnencryptedAccess
            error = ''
        }
    } catch {
        $smb = @{ available = $false; error = [string]$_.Exception.Message }
    }

    $firewall = Get-FirewallInspection
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return @{
        hostname = [string]$env:COMPUTERNAME
        user = [string]$identity.Name
        captured_at = (Get-Date).ToString('o')
        adapters = $adapters
        services = $services
        smb = $smb
        firewall = $firewall
    }
}

function Resolve-PrincipalName {
    param([string]$Principal)
    $account = New-Object System.Security.Principal.NTAccount($Principal)
    $sid = $account.Translate([System.Security.Principal.SecurityIdentifier])
    $resolved = $sid.Translate([System.Security.Principal.NTAccount]).Value
    return @{ name = [string]$resolved; sid = [string]$sid.Value; requested = $Principal }
}
