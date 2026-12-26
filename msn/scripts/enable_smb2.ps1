. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $changed = @()
    $sc = Get-SmbServerConfiguration -ErrorAction Stop
    if (-not $sc.EnableSMB2Protocol) {
        Set-SmbServerConfiguration -EnableSMB2Protocol $true -Force -ErrorAction Stop
        $changed += 'smb2_enabled'
    }
    Write-JsonResult -Data @{ changed = $changed; warnings = @(); smb1_untouched = $true }
} catch {
    Write-JsonError -ErrorRecord $_
}
