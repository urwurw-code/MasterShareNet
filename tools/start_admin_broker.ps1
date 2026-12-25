# Starts the high-integrity admin helper. Called by the MastrNetAdminBroker
# scheduled task at logon (and can be started manually from an elevated shell).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$broker = Join-Path $root 'tools\admin_broker.py'
$pythonw = $null
$candidates = @()
$pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
if ($pyLauncher) {
    foreach ($version in @('-3.15', '-3.12', '-3')) {
        try {
            $exe = & py $version -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) {
                $candidate = Join-Path (Split-Path ([string]$exe | Select-Object -First 1)) 'pythonw.exe'
                if (Test-Path -LiteralPath $candidate) { $candidates += $candidate }
            }
        } catch { }
    }
}
$pythonwCommand = Get-Command pythonw.exe -ErrorAction SilentlyContinue
if ($pythonwCommand) { $candidates += $pythonwCommand.Source }
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path -LiteralPath $candidate)) { $pythonw = $candidate; break }
}
if (-not $pythonw) { throw 'pythonw.exe was not found' }
Start-Process -FilePath $pythonw -ArgumentList @($broker) -WorkingDirectory $root -WindowStyle Hidden
