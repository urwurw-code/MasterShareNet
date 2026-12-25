. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $resolved = @()
    $errors = @()
    foreach ($principal in @($payload.principals)) {
        $text = [string]$principal
        if ([string]::IsNullOrWhiteSpace($text)) {
            $errors += @{ principal = ''; error = 'empty principal name' }
            continue
        }
        try {
            $entry = Resolve-PrincipalName -Principal $text.Trim()
            $resolved += $entry
        } catch {
            $errors += @{ principal = $text; error = [string]$_.Exception.Message }
        }
    }
    Write-JsonResult -Data @{ resolved = $resolved; errors = $errors }
} catch {
    Write-JsonError -ErrorRecord $_
}
