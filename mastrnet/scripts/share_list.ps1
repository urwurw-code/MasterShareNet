. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $shares = @()
    foreach ($share in @(Get-SmbShare -ErrorAction Stop | Where-Object { -not $_.Special })) {
        $access = @()
        try {
            foreach ($entry in @(Get-SmbShareAccess -Name $share.Name -ErrorAction Stop)) {
                $access += @{
                    account = [string]$entry.AccountName
                    access_right = [string]$entry.AccessRight
                    access_type = [string]$entry.AccessControlType
                }
            }
        } catch {
            # Share definitions may be listed even if access list cannot be read.
        }
        $aclSddl = ''
        $aclError = ''
        $pathExists = $false
        if ($share.Path) {
            try {
                $pathExists = Test-Path -LiteralPath $share.Path -PathType Container
                if ($pathExists) { $aclSddl = (Get-Acl -LiteralPath $share.Path -ErrorAction Stop).Sddl }
            } catch {
                $aclError = [string]$_.Exception.Message
            }
        }
        $shares += @{
            name = [string]$share.Name
            path = [string]$share.Path
            description = [string]$share.Description
            access = $access
            path_exists = $pathExists
            acl_sddl = $aclSddl
            acl_error = $aclError
            concurrent_users = [int]$share.ConcurrentUserLimit
            cached = [bool]$share.Cached
            encrypted = [bool]$share.EncryptData
        }
    }
    Write-JsonResult -Data @{ shares = $shares }
} catch {
    Write-JsonError -ErrorRecord $_
}
