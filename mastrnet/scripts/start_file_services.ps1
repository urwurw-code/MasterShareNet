. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $null = Read-JsonPayload
    $changed = @()
    foreach ($name in @('LanmanServer', 'LanmanWorkstation')) {
        $svc = Get-Service -Name $name -ErrorAction Stop | Select-Object -First 1
        if ([string]$svc.StartType -ne 'Automatic') {
            Set-Service -Name $name -StartupType Automatic -ErrorAction Stop
            $changed += ("service_starttype:" + $name)
        }
        if ([string]$svc.Status -ne 'Running') {
            Start-Service -Name $name -ErrorAction Stop
            $changed += ("service_started:" + $name)
        }
    }
    Write-JsonResult -Data @{ changed = $changed; warnings = @() }
} catch {
    Write-JsonError -ErrorRecord $_
}
