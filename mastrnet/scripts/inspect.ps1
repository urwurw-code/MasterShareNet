. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    Write-JsonResult -Data (Get-Inspection)
} catch {
    Write-JsonError -ErrorRecord $_
}
