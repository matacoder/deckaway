param([string]$Fixture, [string]$ClientSource)

$ErrorActionPreference = 'Stop'
$env:PSModulePath = [IO.Path]::Combine($PSHOME, 'Modules') + ';' + $env:PSModulePath
$worker = Join-Path $Fixture 'worker entry'
$programs = Join-Path $Fixture 'installed harness'
$project = Join-Path $Fixture 'project with spaces'
foreach ($folder in $worker, $programs, $project) { $null = [IO.Directory]::CreateDirectory($folder) }
foreach ($name in 'local.ps1', 'local-legacy.ps1') {
    [IO.File]::Copy((Join-Path $ClientSource $name), (Join-Path $worker $name))
}
# Even if a Python executable were unexpectedly found, it cannot make this fixture pass.
[IO.File]::WriteAllText((Join-Path $worker 'local.py'), 'raise RuntimeError("Unexpected Python launcher")')
$definition = @'
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Text;

class FixtureClaude {
    static int Main(string[] args) {
        if (args.Length == 1 && args[0] == "--fixture-child") {
            System.Threading.Thread.Sleep(90000);
            return 0;
        }
        string task;
        using (var reader = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false, true), false))
            task = reader.ReadToEnd().Trim();
        string token = Environment.GetEnvironmentVariable("ANTHROPIC_AUTH_TOKEN");
        string address = Environment.GetEnvironmentVariable("ANTHROPIC_BASE_URL");
        if (String.IsNullOrEmpty(token) || token.Length != 64 ||
            String.IsNullOrEmpty(address) || !address.StartsWith("http://127.0.0.1:") ||
            !address.Contains("/workers/") ||
            args.Any(arg => arg.Contains(token) || arg.Contains(task)) ||
            Environment.GetEnvironmentVariable("DECKAWAY_LOCAL_WORKER") != "1" ||
            Environment.GetEnvironmentVariable("TMUX_PANE") != null ||
            Environment.GetEnvironmentVariable("PANEL_PASSWORD") != null)
            return 4;
        if (Array.IndexOf(args, "Read,Grep,Glob,Edit,Write") < 0 ||
            Array.IndexOf(args, "default") < 0 ||
            Array.IndexOf(args, "--dangerously-skip-permissions") >= 0)
            return 5;
        if (task == "fixture-worker-timeout") {
            ProcessStartInfo info = new ProcessStartInfo(
                Assembly.GetExecutingAssembly().Location, "--fixture-child");
            info.CreateNoWindow = true;
            info.UseShellExecute = false;
            Process child = Process.Start(info);
            File.WriteAllText("worker-child.pid", child.Id.ToString());
            child.WaitForExit();
            return 0;
        }
        if (task != "fixture-worker-\u0416") return 6;
        var request = (HttpWebRequest)WebRequest.Create(address + "/v1/messages?beta=true");
        request.Proxy = null;
        request.AllowAutoRedirect = false;
        request.Headers["Authorization"] = "Bearer " + token;
        request.Method = "POST";
        request.ContentType = "application/json";
        byte[] body = Encoding.ASCII.GetBytes("{\"model\":\"fixture/model\",\"messages\":[]}");
        request.ContentLength = body.Length;
        using (var output = request.GetRequestStream()) output.Write(body, 0, body.Length);
        using (var reply = (HttpWebResponse)request.GetResponse())
            if ((int)reply.StatusCode != 200) return 7;
        File.WriteAllText("worker-proof.txt", task, new UTF8Encoding(false));
        File.WriteAllText("worker-cwd.txt", Environment.CurrentDirectory, new UTF8Encoding(false));
        Console.WriteLine("{\"result\":\"fixture succeeded\",\"is_error\":false}");
        return 0;
    }
}
'@
Add-Type -TypeDefinition $definition -OutputAssembly (Join-Path $programs 'claude.exe') -OutputType ConsoleApplication
$env:Path = @($programs, $PSHOME, [Environment]::SystemDirectory) -join ';'
$env:TMUX_PANE = '%999'
$env:PANEL_PASSWORD = 'fixture-parent-credential'
$local = Join-Path $worker 'local.ps1'
Set-Location -LiteralPath $project
$task = Join-Path $project 'input.txt'
[IO.File]::WriteAllText($task, ('fixture-worker-' + [char]0x0416), (New-Object Text.UTF8Encoding $false))
$originalInputEncoding = [Console]::InputEncoding
try {
    # The hosted runner uses UTF-8 with a preamble. Force the same on other Windows hosts.
    [Console]::InputEncoding = [Text.Encoding]::UTF8
    $result = Get-Content -LiteralPath $task -Encoding UTF8 -Raw | & $local run --harness claude --allow-write --timeout 30
    if ($LASTEXITCODE -ne 0) { throw ('Windows no-Python worker failed: ' + ($result -join ' ')) }
    if ([Console]::InputEncoding.GetPreamble().Length -ne 3) { throw 'The worker changed the caller input encoding' }
} finally { [Console]::InputEncoding = $originalInputEncoding }
$receipt = ($result -join '') | ConvertFrom-Json
if (-not $receipt.ok -or $receipt.harness -ne 'claude' -or $receipt.model -ne 'fixture/model' -or
        $receipt.output -ne 'fixture succeeded') { throw 'Windows worker receipt differed' }
$timeout = 'fixture-worker-timeout' | & $local run --harness claude --allow-write --timeout 4
if ($LASTEXITCODE -eq 0 -or (($timeout -join '') | ConvertFrom-Json).ok) { throw 'The worker did not time out' }
if (-not [IO.File]::Exists((Join-Path $project 'worker-child.pid'))) { throw 'The timeout fixture child did not start' }
$childId = [int][IO.File]::ReadAllText((Join-Path $project 'worker-child.pid'))
$child = Get-Process -Id $childId -ErrorAction SilentlyContinue
if ($child) {
    $null = $child.Handle
    if (-not $child.HasExited -and $child.Path -ieq (Join-Path $programs 'claude.exe')) {
        try {
            $child.Kill()
            $null = $child.WaitForExit(3000)
        } finally { throw 'The Windows worker left its fixture child running' }
    }
}
Write-Output 'WINDOWS_NO_PYTHON_WORKER_PASS'
