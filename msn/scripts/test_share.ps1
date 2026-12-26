. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $name = [string]$payload.name
    $share = Get-SmbShare -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $share) {
        Write-JsonResult -Data @{
            exists = $false
            path_exists = $false
            accessible = $false
            unc = ("\\127.0.0.1\" + $name)
            error = 'The share was not found.'
        }
        exit 0
    }
    $path = [string]$share.Path
    $pathExists = Test-Path -LiteralPath $path -PathType Container
    $unc = "\\127.0.0.1\$name"
    $accessible = $false
    $message = ''
    try {
        $accessible = Test-Path -LiteralPath $unc -ErrorAction Stop
        if (-not $accessible) { $message = 'Windows could not open the loopback UNC path.' }
    } catch {
        $message = [string]$_.Exception.Message
    }
    Write-JsonResult -Data @{
        exists = $true
        path_exists = [bool]$pathExists
        accessible = [bool]$accessible
        unc = $unc
        path = $path
        error = $message
    }
} catch {
    Write-JsonError -ErrorRecord $_
}
