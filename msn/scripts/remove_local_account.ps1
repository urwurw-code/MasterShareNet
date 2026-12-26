. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $name = [string]$payload.name
    if ([string]::IsNullOrWhiteSpace($name)) { throw "Account name is required." }
    # Do not pipe Get-LocalUser into Select-Object -First: the LocalAccounts
    # provider can terminate the pipeline silently when it is stopped early.
    $user = Get-LocalUser -Name $name -ErrorAction SilentlyContinue
    if (-not $user) {
        Write-JsonResult -Data @{ removed = $false; name = $name }
        exit 0
    }
    Remove-LocalUser -Name $name -ErrorAction Stop
    Write-JsonResult -Data @{ removed = $true; name = $name }
} catch {
    Write-JsonError -ErrorRecord $_
}
