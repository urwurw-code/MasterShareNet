. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $allowed = @('LanmanServer', 'LanmanWorkstation', 'FDResPub', 'fdPHost', 'SSDPSRV', 'upnphost')
    $changed = @()
    $warnings = @()
    $entries = @()
    foreach ($saved in @($payload.services)) {
        $name = [string]$saved.name
        if ($allowed -notcontains $name) {
            $warnings += ("Unsupported service skipped: " + $name)
            continue
        }
        $svc = Get-Service -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $svc) {
            $warnings += ("Service not installed: " + $name)
            continue
        }
        $startType = [string]$saved.start_type
        if ($startType -like 'Automatic*') { $startType = 'Automatic' }
        elseif ($startType -notin @('Manual', 'Disabled')) { $startType = 'Manual' }
        $wantRunning = ([string]$saved.status -eq 'Running')
        $entries += @{ name = $name; start_type = $startType; want_running = $wantRunning }
    }

    # Phase 1: stop everything that should not run. Stopping a service can stop
    # dependent services, so all starts happen only after all stops.
    foreach ($entry in $entries) {
        $name = [string]$entry.name
        if ($entry.want_running) { continue }
        $svc = Get-Service -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($svc -and ([string]$svc.Status -eq 'Running')) {
            try {
                Stop-Service -Name $name -Force -ErrorAction Stop
                $changed += ("service_stopped:" + $name)
            } catch {
                $warnings += ("Could not restore " + $name + ": " + [string]$_.Exception.Message)
            }
        }
    }

    # Phase 2: restore startup types while services are not being started yet.
    foreach ($entry in $entries) {
        $name = [string]$entry.name
        $startType = [string]$entry.start_type
        $svc = Get-Service -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $svc) { continue }
        if ([string]$svc.StartType -ne $startType) {
            try {
                Set-Service -Name $name -StartupType $startType -ErrorAction Stop
                $changed += ("service_starttype:" + $name + "=" + $startType)
            } catch {
                $warnings += ("Could not restore " + $name + ": " + [string]$_.Exception.Message)
            }
        }
    }

    # Phase 3: start services that should be running. Re-check status because a
    # stopped dependency could have stopped a service that was running before.
    foreach ($entry in $entries) {
        $name = [string]$entry.name
        if (-not $entry.want_running) { continue }
        $svc = Get-Service -Name $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $svc) { continue }
        $svc.Refresh()
        if ([string]$svc.Status -ne 'Running') {
            try {
                Start-Service -Name $name -ErrorAction Stop
                $changed += ("service_started:" + $name)
            } catch {
                $warnings += ("Could not restore " + $name + ": " + [string]$_.Exception.Message)
            }
        }
    }
    Write-JsonResult -Data @{ changed = $changed; warnings = $warnings }
} catch {
    Write-JsonError -ErrorRecord $_
}
