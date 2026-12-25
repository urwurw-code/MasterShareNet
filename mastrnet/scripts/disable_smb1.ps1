. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $changed = @()
    $sc = Get-SmbServerConfiguration -ErrorAction Stop
    if ($sc.EnableSMB1Protocol) {
        Set-SmbServerConfiguration -EnableSMB1Protocol $false -Force -ErrorAction Stop
        $changed += 'smb1_disabled'
    }
    Write-JsonResult -Data @{ changed = $changed; warnings = @() }
} catch {
    Write-JsonError -ErrorRecord $_
}
