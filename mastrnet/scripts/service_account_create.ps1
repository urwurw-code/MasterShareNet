. (Join-Path $PSScriptRoot '_common.ps1')
try {
    $payload = Read-JsonPayload
    $username = [string]$payload.username
    $password = [string]$payload.password
    if ([string]::IsNullOrWhiteSpace($username)) { throw "Username is required." }
    if ([string]::IsNullOrEmpty($password)) { throw "Password is required." }
    $existing = Get-LocalUser -Name $username -ErrorAction SilentlyContinue
    if ($existing) { throw "A local user with this name already exists." }
    $secure = ConvertTo-SecureString -String $password -AsPlainText -Force
    $description = 'MastrNet network access account'
    if ($payload.description) { $description = [string]$payload.description }
    if ($description.Length -gt 48) { $description = $description.Substring(0, 48) }
    $user = New-LocalUser -Name $username -Password $secure -Description $description -AccountNeverExpires -PasswordNeverExpires -ErrorAction Stop
    Write-JsonResult -Data @{
        name = [string]$user.Name
        sid = [string]$user.SID.Value
        enabled = [bool]$user.Enabled
    }
} catch {
    Write-JsonError -ErrorRecord $_
}
