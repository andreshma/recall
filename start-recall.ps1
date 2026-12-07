<#
.SYNOPSIS
    Starts the local recall service if it is not alive. Meant for SessionStart.

.DESCRIPTION
    1. If service.json points to a live process, that process proves it knows
       the token (GET /proof, an HMAC bound to its port) and /health answers
       with the token, it does nothing (silent). The token is never sent to a
       process that has not proved it, e.g. one that took over the port of a
       service that was killed.
    2. Otherwise it launches `pythonw -I -c ... serve` hidden and DETACHED from
       the session (via Win32_Process.Create, so it does not inherit the hook's
       job object and Claude Code does not kill it when the hook ends). It does
       not wait for the model to load: the session's first prompt may get no
       context (the hook fails open) and the following ones do.
    3. If there is no index, it starts nothing and notes it in start.log.
    4. A healthy service whose /health version differs from the repo's (or
       reports none) is restarted, so a release reaches the running process.
    5. A live service that does not answer is counted in unresponsive.json; after
       -HangChecks session starts over at least -HangMinutes, and only if its
       command line is a recall service, it is killed and relaunched (ADR 0012).

    ALWAYS exits 0. It writes to stdout only after replacing a hung service (one
    line, so the session knows why its first prompts had no book context); a
    failure here must never break or clutter session startup. Details go to
    %LOCALAPPDATA%\recall\start.log.

    Works in Windows PowerShell 5.1 and in pwsh 7: HTTP goes through
    HttpWebRequest with no proxy (Invoke-RestMethod -NoProxy does not exist
    in 5.1).

.NOTES
    Does not touch any other hook or service.
#>
[CmdletBinding()]
param(
    [string]$RecallRoot = $PSScriptRoot,
    [string]$StateDir = $(if ($env:RECALL_HOME) { $env:RECALL_HOME } else { Join-Path $env:LOCALAPPDATA 'recall' }),
    [double]$HealthTimeoutSec = 1.0,
    # A live service that does not answer is killed and replaced after this many
    # session starts spread over at least this many minutes (loading the model
    # takes well under a minute).
    [int]$HangChecks = 3,
    [double]$HangMinutes = 10
)

$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1 leaves $PSScriptRoot empty in param() default
# values; pwsh does not. With this fallback the script works in both.
if (-not $RecallRoot) { $RecallRoot = Split-Path -Parent $MyInvocation.MyCommand.Path }
$log = Join-Path $StateDir 'start.log'

function Write-RecallLog([string]$msg) {
    try {
        if (-not (Test-Path $StateDir)) { New-Item -ItemType Directory -Path $StateDir -Force | Out-Null }
        # Rotation: over 1 MiB -> start.log.1 (a single copy; these are startup lines).
        if ((Test-Path $log) -and (Get-Item $log).Length -gt 1MB) { Move-Item $log "$log.1" -Force }
        Add-Content -Path $log -Value ("{0} {1}" -f (Get-Date -Format s), $msg) -Encoding utf8
    } catch { }
}

function Invoke-RecallGet([int]$Port, [string]$PathAndQuery, [string]$Token) {
    # GET on loopback without any proxy. Returns @{ Code; Body } for any HTTP
    # status; throws only if nothing answered (refused, timeout).
    $req = [System.Net.HttpWebRequest]::Create(('http://127.0.0.1:{0}{1}' -f $Port, $PathAndQuery))
    $req.Proxy = $null
    $req.Method = 'GET'
    $req.KeepAlive = $false
    $req.Timeout = [int]($HealthTimeoutSec * 1000)
    $req.ReadWriteTimeout = [int]($HealthTimeoutSec * 1000)
    if ($Token) { $req.Headers['Authorization'] = 'Bearer ' + $Token }
    $resp = $null
    try {
        $resp = $req.GetResponse()
    } catch {
        # PowerShell may wrap the WebException; an HTTP error still carries a response.
        $ex = $_.Exception
        while ($ex -and -not ($ex -is [System.Net.WebException])) { $ex = $ex.InnerException }
        if (-not $ex -or -not $ex.Response) { throw }
        $resp = $ex.Response
    }
    try {
        $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
        return @{ Code = [int]$resp.StatusCode; Body = $reader.ReadToEnd() }
    } finally {
        $resp.Close()
    }
}

function Get-RecallProof([string]$Token, [string]$Nonce, [int]$Port) {
    # Same as recall.service.server_proof: HMAC-SHA256(token, "recall-proof:<nonce>:<port>").
    $key = [System.Text.Encoding]::ASCII.GetBytes($Token)
    $hmac = New-Object System.Security.Cryptography.HMACSHA256 -ArgumentList (, $key)
    try {
        $mac = $hmac.ComputeHash([System.Text.Encoding]::ASCII.GetBytes(('recall-proof:{0}:{1}' -f $Nonce, $Port)))
    } finally {
        $hmac.Dispose()
    }
    return (($mac | ForEach-Object { $_.ToString('x2') }) -join '')
}

function Test-SameText([string]$a, [string]$b) {
    # Comparison that does not stop at the first different character.
    if ($a.Length -ne $b.Length) { return $false }
    $diff = 0
    for ($i = 0; $i -lt $a.Length; $i++) { $diff = $diff -bor ([int][char]$a[$i] -bxor [int][char]$b[$i]) }
    return ($diff -eq 0)
}

function Get-ProcessCommandLine([int]$Id) {
    # pwsh 7 exposes CommandLine on Process objects; Windows PowerShell 5.1 needs CIM.
    try {
        $p = Get-Process -Id $Id -ErrorAction Stop
        if ($p.PSObject.Properties['CommandLine'] -and $p.CommandLine) { return [string]$p.CommandLine }
    } catch { return $null }
    try { return [string](Get-CimInstance Win32_Process -Filter ("ProcessId={0}" -f $Id) -ErrorAction Stop).CommandLine } catch { return $null }
}

function Test-RecallServeCommand([string]$CommandLine) {
    # The command line this script launches, or `python -m recall serve`.
    if (-not $CommandLine) { return $false }
    return (($CommandLine -match 'from recall\.cli import main' -and $CommandLine -match "\['serve'\]") -or
            ($CommandLine -match '-m\s+recall\s+serve'))
}

function Register-Unresponsive([int]$Id) {
    # Counts session starts that found pid $Id alive but not answering. $true once
    # there were $HangChecks of them over at least $HangMinutes.
    $file = Join-Path $StateDir 'unresponsive.json'
    # Unix seconds, not a date string: pwsh 7's ConvertFrom-Json turns ISO dates
    # into DateTime values and their text form loses the time zone.
    $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $rec = $null
    try { $rec = Get-Content $file -Raw -ErrorAction Stop | ConvertFrom-Json } catch { }
    if (-not $rec -or [int]$rec.pid -ne $Id) {
        $rec = [pscustomobject]@{ pid = $Id; first = $now; checks = 0 }
    }
    $rec.checks = [int]$rec.checks + 1
    try { Set-Content -Path $file -Value ($rec | ConvertTo-Json -Compress) } catch { }
    $minutes = ($now - [long]$rec.first) / 60.0
    return ([int]$rec.checks -ge $HangChecks -and $minutes -ge $HangMinutes)
}

function Get-RepoVersion {
    try {
        $init = Get-Content (Join-Path (Join-Path (Join-Path $RecallRoot 'src') 'recall') '__init__.py') -Raw -ErrorAction Stop
        if ($init -match '__version__\s*=\s*"([^"]+)"') { return $Matches[1] }
    } catch { }
    return $null
}

function Test-RecallHealthy {
    # $true: healthy. $false: launch a new one. $null: alive but not answering.
    # Leaves the pid in $script:SvcPid and the /health body in $script:Health.
    $svcFile = Join-Path $StateDir 'service.json'
    if (-not (Test-Path $svcFile)) { return $false }
    try {
        $svc = Get-Content $svcFile -Raw | ConvertFrom-Json
        $svcPid = [int]$svc.pid
        $port = [int]$svc.port
        $token = [string]$svc.token
    } catch {
        return $false
    }
    if ($port -lt 1 -or $port -gt 65535 -or $svcPid -lt 1 -or -not $token) { return $false }
    $script:SvcPid = $svcPid
    $proc = Get-Process -Id $svcPid -ErrorAction SilentlyContinue
    if (-not $proc) { return $false }
    # Pid reused by another program after a reboot: the service is not alive.
    if ($proc.ProcessName -notmatch '^python') { return $false }
    try {
        $nonce = [Guid]::NewGuid().ToString('N')
        $r = Invoke-RecallGet -Port $port -PathAndQuery ('/proof?nonce={0}' -f $nonce)
        $proof = $null
        if ($r.Code -eq 200) { try { $proof = [string]($r.Body | ConvertFrom-Json).proof } catch { } }
        if (-not $proof -or -not (Test-SameText $proof (Get-RecallProof $token $nonce $port))) {
            # Whatever holds the port does not know the token: service.json is
            # stale. Nothing secret was sent to it and it is not killed.
            Write-RecallLog ("port {0} did not prove the token (HTTP {1}); service.json is stale" -f $port, $r.Code)
            Remove-Item $svcFile -Force -ErrorAction SilentlyContinue
            return $false
        }
        $h = Invoke-RecallGet -Port $port -PathAndQuery '/health' -Token $token
        $body = $null
        try { $body = $h.Body | ConvertFrom-Json } catch { }
        $script:Health = $body
        if ($h.Code -eq 200 -and $body -and $body.ok -eq $true) { return $true }
        if ($h.Code -eq 503) {
            # The service gave up (unrecoverable engine) and is exiting. Kill it
            # in case it lingers, but only the pid that the proven server reports.
            if ($body -and [int]$body.pid -eq $svcPid) {
                Write-RecallLog ("service degraded (503, pid {0}); restarting it" -f $svcPid)
                Stop-Process -Id $svcPid -Force -ErrorAction SilentlyContinue
            } else {
                Write-RecallLog ("service degraded (503) but it reports a pid other than {0}; not killing it" -f $svcPid)
            }
            Remove-Item $svcFile -Force -ErrorAction SilentlyContinue
            return $false
        }
        Write-RecallLog ("unexpected /health answer (HTTP {0})" -f $h.Code)
        return $null
    } catch {
        # Process alive but not answering: it may be loading the model. Do not
        # launch another; `recall serve` itself exits if one is already alive.
        return $null
    }
}

$script:SvcPid = 0
$script:Health = $null
$restarted = $false
try {
    $state = Test-RecallHealthy
    $unresponsive = Join-Path $StateDir 'unresponsive.json'
    $svcFile = Join-Path $StateDir 'service.json'
    if ($state -eq $true) {
        Remove-Item $unresponsive -Force -ErrorAction SilentlyContinue
        # A long-lived service keeps the code it started with: restart it when the
        # repo holds another version (or it is too old to report one). It proved
        # the token and reports its own pid, so that pid is the one stopped.
        $repoVersion = Get-RepoVersion
        $running = $null
        if ($script:Health -and $script:Health.PSObject.Properties['version']) { $running = [string]$script:Health.version }
        if (-not $repoVersion -or $running -eq $repoVersion) { exit 0 }
        if ([int]$script:Health.pid -ne $script:SvcPid) { exit 0 }
        $shown = if ($running) { $running } else { 'unknown' }
        Write-RecallLog ("service pid {0} runs version {1}, repo has {2}; restarting it" -f $script:SvcPid, $shown, $repoVersion)
        Stop-Process -Id $script:SvcPid -Force -ErrorAction SilentlyContinue
        Remove-Item $svcFile -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 500
    } elseif ($null -eq $state) {
        if (-not (Register-Unresponsive $script:SvcPid)) {
            Write-RecallLog 'service alive but not answering /health; not launching another'
            exit 0
        }
        # Still not answering after several session starts over several minutes:
        # a hang the in-process watchdog did not catch (2026-11-28: 3 days without
        # context). Kill it only if it is a recall service process.
        $cl = Get-ProcessCommandLine $script:SvcPid
        if (-not (Test-RecallServeCommand $cl)) {
            Write-RecallLog ("pid {0} has not answered for {1} checks but is not a recall serve process; not killing it" -f $script:SvcPid, $HangChecks)
            exit 0
        }
        Write-RecallLog ("service pid {0} did not answer for {1} checks over {2} min; killing and relaunching it" -f $script:SvcPid, $HangChecks, $HangMinutes)
        Stop-Process -Id $script:SvcPid -Force -ErrorAction SilentlyContinue
        Remove-Item $svcFile, $unresponsive -Force -ErrorAction SilentlyContinue
        $restarted = $true
        Start-Sleep -Milliseconds 500
    }

    $db = Join-Path $StateDir 'index.sqlite3'
    if (-not (Test-Path $db)) { Write-RecallLog "no index at $db; run 'recall index'"; exit 0 }

    $pyw = Join-Path $RecallRoot '.venv\Scripts\pythonw.exe'
    if (-not (Test-Path $pyw)) { Write-RecallLog "missing $pyw"; exit 0 }

    # Win32_Process.Create starts the process with the registry environment, not
    # this one: a RECALL_HOME set for this script would not reach the service,
    # which would then serve (and write service.json into) the default state
    # dir. So the state dir is passed as an argument and set before recall is
    # imported. The recall package sets HF_HUB_OFFLINE=1 itself on import.
    $stateFull = [System.IO.Path]::GetFullPath($StateDir)
    # A trailing backslash would escape the closing quote (MSVCRT rules): double it.
    $stateArg = $stateFull -replace '(\\+)$', '$1$1'
    $code = "import os,sys;os.environ['RECALL_HOME']=sys.argv[1];from recall.cli import main;sys.exit(main(['serve']))"
    $cmd = '"{0}" -I -c "{1}" "{2}"' -f $pyw, $code, $stateArg
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine      = $cmd
        CurrentDirectory = $RecallRoot
    }
    Write-RecallLog ("launched recall serve (pid {0}, rc {1}, state {2})" -f $r.ProcessId, $r.ReturnValue, $stateFull)
    if ($restarted) {
        # The only line this script ever prints: the session should know why the
        # first prompts may have no book context.
        Write-Output 'recall: the book search service had stopped answering and was restarted.'
    }
} catch {
    Write-RecallLog ("error: {0}" -f $_.Exception.Message)
}
exit 0
