. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $name = [string]$payload.name
    $path = [string]$payload.path
    $description = [string]$payload.description
    $access = [string]$payload.access
    $mode = [string]$payload.mode
    $principals = @()
    foreach ($item in @($payload.principals)) {
        $text = [string]$item
        if (-not [string]::IsNullOrWhiteSpace($text)) { $principals += $text }
    }
    if ([string]::IsNullOrWhiteSpace($name)) { throw "Share name is required." }
    if ([string]::IsNullOrWhiteSpace($path)) { throw "Share path is required." }
    if ($principals.Count -eq 0) { throw "At least one principal is required." }
    $rightsMap = @{ read = 'Read'; change = 'Change'; full = 'Full' }
    if (-not $rightsMap.ContainsKey($access)) { throw "Unsupported access level." }
    $right = $rightsMap[$access]
    if (-not (Test-Path -LiteralPath $path -PathType Container)) {
        throw "The folder does not exist."
    }

    function Test-SamePrincipal {
        param([string]$Left, [string]$Right)
        if ($Left -ieq $Right) { return $true }
        $leftLeaf = $Left -replace '^.*\\', ''
        $rightLeaf = $Right -replace '^.*\\', ''
        if (($Left -notmatch '\\' -or $Right -notmatch '\\') -and ($leftLeaf -ieq $rightLeaf)) {
            return $true
        }
        return $false
    }

    $existing = Get-SmbShare -Name $name -ErrorAction SilentlyContinue
    if ($mode -eq 'new') {
        if ($existing) { throw "A share with this name already exists." }
        $params = @{
            Name = $name
            Path = $path
            Description = $description
            ErrorAction = 'Stop'
        }
        if ($access -eq 'read') { $params['ReadAccess'] = $principals }
        elseif ($access -eq 'change') { $params['ChangeAccess'] = $principals }
        else { $params['FullAccess'] = $principals }
        $null = New-SmbShare @params
    } elseif ($mode -eq 'edit') {
        if (-not $existing) { throw "The share no longer exists." }
        Set-SmbShare -Name $name -Description $description -Force -ErrorAction Stop
        $current = @(Get-SmbShareAccess -Name $name -ErrorAction Stop)
        foreach ($entry in $current) {
            if ([string]$entry.AccessControlType -ne 'Allow') { continue }
            $matched = $false
            foreach ($principal in $principals) {
                if ((Test-SamePrincipal -Left ([string]$entry.AccountName) -Right $principal) -and ([string]$entry.AccessRight -eq $right)) {
                    $matched = $true
                    break
                }
            }
            if (-not $matched) {
                Revoke-SmbShareAccess -Name $name -AccountName ([string]$entry.AccountName) -Force -ErrorAction Stop
            }
        }
        $after = @(Get-SmbShareAccess -Name $name -ErrorAction Stop)
        foreach ($principal in $principals) {
            $has = $false
            foreach ($entry in $after) {
                if ([string]$entry.AccessControlType -ne 'Allow') { continue }
                if ((Test-SamePrincipal -Left ([string]$entry.AccountName) -Right $principal) -and ([string]$entry.AccessRight -eq $right)) {
                    $has = $true
                    break
                }
            }
            if (-not $has) {
                Grant-SmbShareAccess -Name $name -AccountName $principal -AccessRight $right -Force -ErrorAction Stop
            }
        }
    } else {
        throw "Unsupported share operation mode."
    }

    $final = @()
    foreach ($entry in @(Get-SmbShareAccess -Name $name -ErrorAction Stop)) {
        $final += @{
            account = [string]$entry.AccountName
            access_right = [string]$entry.AccessRight
            access_type = [string]$entry.AccessControlType
        }
    }
    Write-JsonResult -Data @{ name = $name; path = $path; access = $final; right = $right }
} catch {
    Write-JsonError -ErrorRecord $_
}
