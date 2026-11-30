# Integration test of the official pinned binaries and the native panel. Uses a disposable Windows profile.
param([switch]$ProbeTailnet)

$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -ne 'Desktop') { throw 'Run with Windows PowerShell 5.1.' }
$source = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$fixture = Join-Path $env:TEMP ('DeckAway Test ' + [Guid]::NewGuid().ToString('N').Substring(0,8))
$oldHome = $env:USERPROFILE
$oldLocal = $env:LOCALAPPDATA
$oldSkip = $env:AGENT_DECK_NO_MAIN
try {
    $env:AGENT_DECK_NO_MAIN = '1'
    . (Join-Path $source 'install-windows.ps1')
    $scope = Get-DeckAwayFirewallScope 'http://100.70.80.90:8791' 'Tailscale fixture' 'Private'
    if ($scope.InterfaceAlias -ne 'Tailscale fixture' -or $scope.Profile -ne 'Private' -or
        $scope.LocalAddress -ne '100.70.80.90' -or $scope.RemoteAddress -ne '100.64.0.0/10' -or
        $scope.Protocol -ne 'TCP' -or $scope.LocalPort -ne 8791) { throw 'Firewall scope changed.' }
    $env:USERPROFILE = Join-Path $fixture 'home'
    $env:LOCALAPPDATA = Join-Path $fixture 'local'
    $app = Join-Path $fixture 'app'
    $testIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $testConfigParent = Join-Path $env:USERPROFILE '.config'
    [IO.Directory]::CreateDirectory($testConfigParent) | Out-Null
    $testConfig = Join-Path $testConfigParent 'cc-panel'
    Protect-DeckAwayDirectory $testConfig $testIdentity.User
    $settingsProbe = Join-Path $testConfig 'owner-probe'
    [IO.File]::WriteAllText($settingsProbe, 'fixture')
    Set-DeckAwaySettingsOwner $settingsProbe $testIdentity
    Assert-DeckAwayOwned $settingsProbe $testIdentity.User
    $replacementProbe = Join-Path $testConfig 'replacement-probe'
    [IO.File]::WriteAllText($replacementProbe, 'replacement')
    [IO.File]::Replace($replacementProbe, $settingsProbe, [NullString]::Value)
    if ([IO.File]::ReadAllText($settingsProbe) -ne 'replacement') { throw 'Could not restore settings atomically.' }
    if ($testIdentity.Owner -ne $testIdentity.User) {
        $existingDirectory = Join-Path $fixture 'existing-owner'
        [IO.Directory]::CreateDirectory($existingDirectory) | Out-Null
        $existingOwner = (Get-Acl -LiteralPath $existingDirectory).GetOwner([Security.Principal.SecurityIdentifier])
        if ($existingOwner -ne $testIdentity.User) {
            $refused = $false
            try { Protect-DeckAwayDirectory $existingDirectory $testIdentity.User } catch { $refused = $true }
            if (-not $refused -or (Get-Acl -LiteralPath $existingDirectory).GetOwner([Security.Principal.SecurityIdentifier]) -ne $existingOwner) {
                throw 'An existing directory changed ownership.'
            }
        }
    }
    if (-not (Get-Acl -LiteralPath $testConfig).AreAccessRulesProtected) { throw 'Configuration ACL inherits permissions.' }
    Write-Host "Private configuration uses the signed-in owner (default owner matches user: $($testIdentity.Owner -eq $testIdentity.User))."
    [IO.Directory]::CreateDirectory($env:LOCALAPPDATA) | Out-Null
    [IO.Directory]::CreateDirectory($app) | Out-Null
    foreach ($name in @('panel','integrations','locales')) {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination $app -Recurse
    }
    Write-Host 'Staging the pinned Windows runtime...'
    Install-DeckAwayRuntime $app
    $python = Join-Path $app 'python\python.exe'
    & $python -m integrations.windows_native verify
    if ($LASTEXITCODE -ne 0) { throw 'Could not stage the pinned runtime.' }
    if ($ProbeTailnet) {
        & $python (Join-Path $PSScriptRoot 'native-smoke.py') $app (Get-DeckAwayTailnetAddress)
    } else {
        & $python (Join-Path $PSScriptRoot 'native-smoke.py') $app
    }
    if ($LASTEXITCODE -ne 0) { throw 'Native Windows smoke test failed.' }
} finally {
    $env:USERPROFILE = $oldHome
    $env:LOCALAPPDATA = $oldLocal
    $env:AGENT_DECK_NO_MAIN = $oldSkip
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction SilentlyContinue }
}
