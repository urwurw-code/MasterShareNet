. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $currentSid = $identity.User.Value
    $currentName = $identity.Name
    $users = @()
    $seen = @{}
    foreach ($user in @(Get-LocalUser -ErrorAction Stop)) {
        if (-not $user.Enabled) { continue }
        $sid = [string]$user.SID.Value
        if ($seen.ContainsKey($sid)) { continue }
        $seen[$sid] = $true
        $users += @{
            name = [string]$user.Name
            full_name = [string]$user.FullName
            description = [string]$user.Description
            sid = $sid
            is_current = ($sid -eq $currentSid)
            kind = 'user'
        }
    }
    $groups = @()
    foreach ($group in @(Get-LocalGroup -ErrorAction Stop)) {
        $sid = ''
        try { $sid = [string]$group.SID.Value } catch { }
        if (-not $sid) { continue }
        if ($seen.ContainsKey($sid)) { continue }
        $seen[$sid] = $true
        $groups += @{
            name = [string]$group.Name
            sid = $sid
            kind = 'group'
            builtin = $true
            description = [string]$group.Description
        }
    }
    foreach ($sidText in @('S-1-1-0', 'S-1-5-11', 'S-1-5-32-545', 'S-1-5-32-546')) {
        if ($seen.ContainsKey($sidText)) { continue }
        try {
            $sid = New-Object System.Security.Principal.SecurityIdentifier($sidText)
            $name = $sid.Translate([System.Security.Principal.NTAccount]).Value
            $seen[$sidText] = $true
            $groups += @{
                name = [string]$name
                sid = $sidText
                kind = 'group'
                builtin = $true
                description = ''
            }
        } catch { }
    }
    Write-JsonResult -Data @{
        current_user = [string]$currentName
        current_sid = [string]$currentSid
        users = $users
        groups = $groups
    }
} catch {
    Write-JsonError -ErrorRecord $_
}
