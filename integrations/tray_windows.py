"""The Windows notification area icon: PowerShell and WinForms draw it, Edge in app mode is the window."""
import os
from pathlib import Path
import struct
import subprocess

from .private_files import write_private

# ASCII only: Windows PowerShell 5.1. Every shown text comes from the panel.
SCRIPT = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing, System.Net.Http
$config = Join-Path $env:USERPROFILE '.config\cc-panel'
$off = Join-Path $config 'tray-off'
$state = @{ Menu = $null; Shown = ''; Next = [DateTime]::MinValue; Status = $null; Link = $null }
$handler = New-Object System.Net.Http.HttpClientHandler
$handler.UseProxy = $false
$client = New-Object System.Net.Http.HttpClient($handler)
$client.Timeout = [TimeSpan]::FromSeconds(15)

function Read-Settings {
    [IO.File]::ReadAllText((Join-Path $config 'tray.json')) | ConvertFrom-Json
}

function Get-Proof([string]$Key, [string]$Stamp, [string]$Path) {
    $bytes = New-Object byte[] ($Key.Length / 2)
    for ($i = 0; $i -lt $bytes.Length; $i++) { $bytes[$i] = [Convert]::ToByte($Key.Substring(2 * $i, 2), 16) }
    $hmac = New-Object System.Security.Cryptography.HMACSHA256(, $bytes)
    try { $hash = $hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes("$Stamp|$Path")) } finally { $hmac.Dispose() }
    -join ($hash | ForEach-Object { $_.ToString('x2') })
}

function Send-Request([string]$Path) {
    # Read each time: a reinstallation can change the port.
    $settings = Read-Settings
    $stamp = [string][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $request = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Get, "http://127.0.0.1:$($settings.port)$Path")
    $request.Headers.Add('X-DeckAway-Tray', "$stamp.$(Get-Proof $settings.key $stamp $Path)")
    $client.SendAsync($request)
}

function Read-Answer($Task) {
    if ($Task.IsFaulted -or $Task.IsCanceled) { return $null }
    $answer = $Task.Result
    try {
        if (-not $answer.IsSuccessStatusCode) { return $null }
        $bytes = $answer.Content.ReadAsByteArrayAsync().Result
        [Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
    } catch { $null } finally { $answer.Dispose() }
}

function Get-Edge {
    foreach ($hive in @('HKLM:', 'HKCU:')) {
        $key = Get-Item -LiteralPath "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe" -ErrorAction SilentlyContinue
        if ($key -and ($path = $key.GetValue('')) -and (Test-Path -LiteralPath $path)) { return $path }
    }
}

function Open-Panel($Answer) {
    if (-not $Answer -or $Answer.token -notmatch '^[0-9a-f]{64}$') { return $false }
    $url = "http://127.0.0.1:$((Read-Settings).port)/direct#$($Answer.token)"
    $edge = Get-Edge
    if ($edge) { Start-Process -FilePath $edge -ArgumentList "--no-first-run --app=$url" } else { Start-Process $url }
    return $true
}

function Save-Shortcut {
    $path = Join-Path ([Environment]::GetFolderPath('Programs')) 'DeckAway.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($path)
    if ((Test-Path -LiteralPath $path) -and $link.Arguments -ne '-m integrations.tray') { return }
    $link.TargetPath = Join-Path $env:DECKAWAY_ROOT 'python\pythonw.exe'
    $link.Arguments = '-m integrations.tray'
    $link.WorkingDirectory = $env:DECKAWAY_ROOT
    $link.IconLocation = (Join-Path $config 'tray.ico') + ',0'
    $link.Save()
}

function Add-Line($Items, [string]$Text) {
    $item = New-Object System.Windows.Forms.ToolStripMenuItem($Text.Replace('&', '&&'))
    $item.Enabled = $false
    [void]$Items.Add($item)
}

function Update-Menu {
    $labels = (Read-Settings).labels
    $title = if ($state.Menu) { $state.Menu.title } else { $labels.offline }
    $view = ConvertTo-Json -Compress -Depth 5 @($title, $state.Menu, $labels)
    if ($view -eq $state.Shown) { return }
    $state.Shown = $view
    $items = $menu.Items
    $items.Clear()
    Add-Line $items $title
    foreach ($group in $state.Menu.groups) {
        if (-not $group) { continue }
        [void]$items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
        foreach ($line in $group) { Add-Line $items $line }
    }
    [void]$items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
    $open = $items.Add($labels.open)
    $open.Font = New-Object System.Drawing.Font($open.Font, [System.Drawing.FontStyle]::Bold)
    $open.add_Click({ Request-Window })
    $items.Add($labels.hide).add_Click({
        [IO.File]::WriteAllText($off, '')
        $icon.Visible = $false
        [System.Windows.Forms.Application]::Exit()
    })
    $tip = if ($state.Menu -and $state.Menu.waiting) { $title + "`n" + $state.Menu.groups[0][-1] } else { $title }
    $icon.Text = $tip.Substring(0, [Math]::Min(63, $tip.Length))  # The limit of Windows Forms.
}

function Request-Window {
    if (-not $state.Link) { try { $state.Link = Send-Request '/api/tray_link' } catch { Show-Offline } }
}

function Show-Offline {
    $icon.ShowBalloonTip(5000, 'DeckAway', (Read-Settings).labels.offline, [System.Windows.Forms.ToolTipIcon]::Warning)
}

function Step-Tray {
    if ($state.Link -and $state.Link.IsCompleted) {
        $answer = Read-Answer $state.Link
        $state.Link = $null
        if (-not (Open-Panel $answer)) { Show-Offline }
    }
    if ($state.Status) {
        if (-not $state.Status.IsCompleted) { return }
        $state.Menu = Read-Answer $state.Status
        $state.Status = $null
        # A panel that restarts for an update is back within seconds.
        $state.Next = [DateTime]::UtcNow.AddSeconds($(if ($state.Menu) { 60 } else { 5 }))
        Update-Menu
    } elseif ([DateTime]::UtcNow -ge $state.Next) {
        $state.Next = [DateTime]::UtcNow.AddSeconds(5)
        $state.Status = Send-Request '/api/tray'
    }
}

function Start-Tray {
    $created = $false
    $mutex = New-Object System.Threading.Mutex($true, 'Local\DeckAwayTray', [ref]$created)
    if ($env:DECKAWAY_TRAY_MODE -eq 'open') {
        [IO.File]::Delete($off)
        try { $link = Send-Request '/api/tray_link'; [void]$link.Wait(15000) } catch { $link = $null }
        if ((-not $link -or -not (Open-Panel (Read-Answer $link))) -and -not $created) {
            [void][System.Windows.Forms.MessageBox]::Show((Read-Settings).labels.offline, 'DeckAway')
        }
    }
    if (-not $created) { return }
    try { Save-Shortcut } catch { }  # The icon works without the Start menu entry.
    $bitmap = New-Object System.Drawing.Bitmap((Join-Path $env:DECKAWAY_ROOT 'panel\icon-192.png'))
    $small = New-Object System.Drawing.Bitmap($bitmap, 32, 32)
    $icon.Icon = [System.Drawing.Icon]::FromHandle($small.GetHicon())
    $icon.ContextMenuStrip = $menu
    $icon.add_MouseUp({
        param($origin, $click)
        if ($click.Button -ne [System.Windows.Forms.MouseButtons]::Left) { return }
        # Windows Forms opens the menu correctly placed only through this method of its own.
        $flags = [Reflection.BindingFlags]'Instance, NonPublic'
        [void][System.Windows.Forms.NotifyIcon].GetMethod('ShowContextMenu', $flags).Invoke($icon, $null)
    })
    $icon.add_BalloonTipClicked({ Request-Window })
    $menu.add_Opening({ $state.Next = [DateTime]::MinValue })
    Update-Menu
    $icon.Visible = $true
    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = 250
    $timer.add_Tick({ try { Step-Tray } catch { $state.Status = $null; $state.Link = $null } })
    $timer.Start()
    try { [System.Windows.Forms.Application]::Run() } finally { $icon.Dispose(); $mutex.Dispose() }
}

$menu = New-Object System.Windows.Forms.ContextMenuStrip
$icon = New-Object System.Windows.Forms.NotifyIcon
if (-not $env:DECKAWAY_TRAY_NO_MAIN) { Start-Tray }
'''


def ico(png):
    """A one-picture .ico around the panel's own 192 px icon; Windows reads PNG inside it."""
    return struct.pack('<HHH', 0, 1, 1) + struct.pack('<BBBBHHII', 192, 192, 0, 0, 1, 32, len(png), 22) + png


def launch(panel, mode='auto'):
    from .windows import encoded
    from .windows_native import CONFIG, WINDOWS_SHELL
    write_private(CONFIG / 'tray.ico', ico((Path(panel) / 'icon-192.png').read_bytes()))
    # A second copy finds the first one's mutex and leaves.
    subprocess.Popen([str(WINDOWS_SHELL), '-NoLogo', '-NoProfile', '-STA', '-EncodedCommand', encoded(SCRIPT)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=CONFIG,
                     env={**os.environ, 'DECKAWAY_ROOT': str(Path(panel).parent), 'DECKAWAY_TRAY_MODE': mode},
                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
