. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $name = [string]$payload.name
    if ([string]::IsNullOrWhiteSpace($name)) { throw "Share name is required." }
    $existing = Get-SmbShare -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $existing) {
        Write-JsonResult -Data @{ removed = $false; path = ''; name = $name }
        exit 0
    }
    $path = [string]$existing.Path
    # Removes only the SMB share. The folder and its contents are never deleted.
    Remove-SmbShare -Name $name -Force -ErrorAction Stop
    Write-JsonResult -Data @{ removed = $true; path = $path; name = $name }
} catch {
    Write-JsonError -ErrorRecord $_
}
