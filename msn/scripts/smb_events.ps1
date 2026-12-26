. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $hours = 24
    if ($payload.hours) { $hours = [int]$payload.hours }
    $start = (Get-Date).AddHours(-$hours)
    $errors = @()
    $providers = @('Srv', 'SmbClient', 'LanmanServer', 'LanmanWorkstation')
    try {
        $events = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; StartTime = $start; Level = 1, 2, 3 } -MaxEvents 300 -ErrorAction SilentlyContinue)
        foreach ($ev in $events) {
            if ($providers -notcontains [string]$ev.ProviderName) { continue }
            $msg = [string]$ev.Message
            if ($msg.Length -gt 500) { $msg = $msg.Substring(0, 500) }
            $errors += @{
                time = $ev.TimeCreated.ToString('o')
                provider = [string]$ev.ProviderName
                id = [int]$ev.Id
                level = [string]$ev.LevelDisplayName
                message = $msg
            }
            if ($errors.Count -ge 10) { break }
        }
    } catch {
        # Empty result or no access to the System log is not fatal for diagnostics.
    }
    Write-JsonResult -Data @{ available = $true; errors = $errors; hours = $hours }
} catch {
    Write-JsonError -ErrorRecord $_
}
