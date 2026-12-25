. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $path = [string]$payload.path
    $access = [string]$payload.access
    $principals = @()
    foreach ($item in @($payload.principals)) {
        $text = [string]$item
        if (-not [string]::IsNullOrWhiteSpace($text)) { $principals += $text }
    }
    $managed = @($payload.managed)

    if ([string]::IsNullOrWhiteSpace($path)) { throw "Folder path is required." }
    if (-not (Test-Path -LiteralPath $path -PathType Container)) { throw "The folder does not exist." }
    $rightsMap = @{ read = 0x001200A9; change = 0x001301BF; full = 0x001F01FF }
    if (-not $rightsMap.ContainsKey($access) -and $principals.Count -gt 0) {
        throw "Unsupported access level."
    }
    $requiredInt = 0
    if ($rightsMap.ContainsKey($access)) { $requiredInt = [int]$rightsMap[$access] }
    $required = [System.Security.AccessControl.FileSystemRights]$requiredInt
    $inherit = [System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit
    $prop = [System.Security.AccessControl.PropagationFlags]::None
    $allow = [System.Security.AccessControl.AccessControlType]::Allow

    $acl = Get-Acl -LiteralPath $path -ErrorAction Stop

    # Remove only ACEs that this program previously added and recorded.
    foreach ($m in $managed) {
        $principal = [string]$m.principal
        $oldRights = 0
        try { $oldRights = [int]$m.rights } catch { $oldRights = 0 }
        if ([string]::IsNullOrWhiteSpace($principal) -or $oldRights -le 0) { continue }
        $oldRule = New-Object System.Security.AccessControl.FileSystemAccessRule(
            $principal,
            [System.Security.AccessControl.FileSystemRights]$oldRights,
            $inherit,
            $prop,
            $allow
        )
        [void]$acl.RemoveAccessRuleSpecific($oldRule)
    }

    $newManaged = @()
    $resolvedNames = @()
    $syncMask = 0x00100000
    $needMask = $requiredInt -band (-bnot $syncMask)
    $existingRules = @($acl.GetAccessRules($true, $true, [System.Security.Principal.NTAccount]))

    if ($principals.Count -gt 0) {
        foreach ($principal in $principals) {
            $account = New-Object System.Security.Principal.NTAccount($principal)
            $sid = $account.Translate([System.Security.Principal.SecurityIdentifier])
            $resolved = $sid.Translate([System.Security.Principal.NTAccount]).Value
            $resolvedNames += [string]$resolved
            $hasAccess = $false
            foreach ($rule in $existingRules) {
                if ([string]$rule.AccessControlType -ne 'Allow') { continue }
                if ([string]$rule.IdentityReference.Value -ine [string]$resolved) { continue }
                if (-not $rule.IsInherited) {
                    $flags = [int]$rule.InheritanceFlags
                    # Explicit ACE must apply to this folder, subfolders and files.
                    if (($flags -band 3) -ne 3) { continue }
                }
                $existingInt = [int]$rule.FileSystemRights
                if (($existingInt -band $needMask) -eq $needMask) {
                    $hasAccess = $true
                    break
                }
            }
            if (-not $hasAccess) {
                $newRule = New-Object System.Security.AccessControl.FileSystemAccessRule(
                    [string]$resolved,
                    $required,
                    $inherit,
                    $prop,
                    $allow
                )
                $acl.AddAccessRule($newRule)
                $newManaged += @{ principal = [string]$resolved; rights = $requiredInt }
            }
        }
    }

    Set-Acl -LiteralPath $path -AclObject $acl -ErrorAction Stop
    Write-JsonResult -Data @{
        path = $path
        managed = $newManaged
        resolved_principals = $resolvedNames
    }
} catch {
    Write-JsonError -ErrorRecord $_
}
