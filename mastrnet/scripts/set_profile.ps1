. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $idx = [int]$payload.interface_index
    $category = [string]$payload.category
    if (@('Private', 'Public') -notcontains $category) {
        throw "Only Private and Public network categories can be set."
    }
    $profile = Get-NetConnectionProfile -InterfaceIndex $idx -ErrorAction Stop | Select-Object -First 1
    if (-not $profile) { throw "Network profile was not found for this adapter." }
    $previous = [string]$profile.NetworkCategory
    if ($previous -eq 'DomainAuthenticated') {
        throw "A domain-authenticated network cannot be switched by this program."
    }
    if ($previous -eq $category) {
        Write-JsonResult -Data @{ changed = $false; previous = $previous; current = $previous; interface_index = $idx }
        exit 0
    }
    Set-NetConnectionProfile -InterfaceIndex $idx -NetworkCategory $category -ErrorAction Stop
    $profile = Get-NetConnectionProfile -InterfaceIndex $idx -ErrorAction Stop | Select-Object -First 1
    Write-JsonResult -Data @{
        changed = $true
        previous = $previous
        current = [string]$profile.NetworkCategory
        interface_index = $idx
    }
} catch {
    Write-JsonError -ErrorRecord $_
}
