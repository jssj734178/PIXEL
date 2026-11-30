# M4 acceptance test: 5 runs of `pixel run "open D2L, go to 2C03, open its content page"`.
# A trial passes only if the run exits 0 (finish) AND PIXEL's Chrome independently
# shows a D2L content page (a tab URL containing /d2l/le/content/), checked over
# its DevTools port. Done means 3/5 or better.
#
# Before running:
#   1. uv run python -m pixel.cli open chrome     (opens PIXEL's own Chrome profile)
#   2. Log into D2L in that window, then leave it open.
# Then run it from the repo root and step away (it needs no input between trials):
#   powershell -ExecutionPolicy Bypass -File scripts\trial_d2l.ps1
# Between trials the script resets PIXEL's Chrome to a single blank tab. Your own
# Chrome is a separate process and is never touched.

param([int]$Trials = 5, [int]$Port = 9222, [string]$Course = "2C03")

$task = "open D2L, go to $Course, open its content page"
$base = "http://127.0.0.1:$Port"
$passed = 0
$results = @()

function Get-Tabs {
    (Invoke-RestMethod -Uri "$base/json/list" -TimeoutSec 3) |
        Where-Object { $_.type -eq "page" }
}

function Reset-Chrome {
    # Open one blank tab, then close every other tab, so each trial starts the same way.
    $blank = Invoke-RestMethod -Method Put -Uri "$base/json/new?about:blank" -TimeoutSec 3
    foreach ($t in Get-Tabs) {
        if ($t.id -ne $blank.id) {
            Invoke-RestMethod -Uri "$base/json/close/$($t.id)" -TimeoutSec 3 | Out-Null
        }
    }
}

try { Get-Tabs | Out-Null } catch {
    Write-Host "PIXEL's Chrome is not running on port $Port." -ForegroundColor Red
    Write-Host "Run: uv run python -m pixel.cli open chrome   then log into D2L and run this again."
    exit 1
}

$quotaRetried = $false
for ($i = 1; $i -le $Trials; $i++) {
    Write-Host ""
    if ($i -gt 1) {
        # Gemini's free tier also has a per-minute limit (a trial is up to 15 calls in
        # about 30 s), so let the minute roll over between trials.
        Write-Host "waiting 60 s so Gemini's per-minute limit resets..." -ForegroundColor DarkGray
        Start-Sleep -Seconds 60
    }
    Write-Host "=== trial $i of $Trials ===" -ForegroundColor Cyan
    Reset-Chrome
    Start-Sleep -Seconds 1

    # --verbose lines (model errors included) go to stderr; 2>&1 plus "$_" keeps them as plain text.
    $ErrorActionPreference = "Continue"
    uv run python -m pixel.cli run $task --no-confirm -v 2>&1 | ForEach-Object { "$_" } |
        Tee-Object -Variable runOut | Out-Host
    $code = $LASTEXITCODE
    $all = $runOut -join "`n"

    # A Gemini quota error means the trial ran on the fallbacks, which doesn't test the
    # normal chain, so it doesn't count. The first time, assume the per-minute limit:
    # wait and redo the trial. A second time, assume the daily limit and stop.
    if ($all -match 'exceeded your current quota|RESOURCE_EXHAUSTED') {
        $detail = [regex]::Match($all, '(?i)(quota_metric|quotaId|limit:|per ?(minute|day)|retry in)[^\n]{0,80}').Value
        if ($detail) { Write-Host "quota detail: $detail" -ForegroundColor DarkGray }
        if (-not $quotaRetried) {
            $quotaRetried = $true
            Write-Host "Gemini quota hit; waiting 65 s and redoing trial $i (it doesn't count)." -ForegroundColor Yellow
            Start-Sleep -Seconds 65
            $i--
            continue
        }
        $results += "trial ${i}: STOPPED (Gemini quota exceeded again; this trial does not count)"
        Write-Host "Gemini's quota is still exceeded. Stopping; it's probably the daily limit (resets midnight Pacific)." -ForegroundColor Red
        $Trials = $i - 1
        break
    }

    Start-Sleep -Seconds 1
    try { $tabs = @(Get-Tabs) } catch {
        $results += "trial ${i}: STOPPED (PIXEL's Chrome closed; this trial does not count)"
        Write-Host "PIXEL's Chrome is gone. Reopen it, log in again, then rerun." -ForegroundColor Red
        $Trials = $i - 1
        break
    }
    # Landing on a login page means the D2L session is gone; later trials would only
    # spend model calls asking you to log in.
    $login = @($tabs | Where-Object { $_.title -match '^Log ?in\b|Sign in' -or
                                       $_.url -match 'login|signin|sso|saml|adfs|microsoftonline' })
    if ($login.Count -gt 0 -and $code -ne 0) {
        $results += "trial ${i}: STOPPED (logged out of D2L; this trial does not count)"
        Write-Host "PIXEL's Chrome is on a login page. Log in again there, then rerun." -ForegroundColor Red
        $Trials = $i - 1
        break
    }
    $content = @($tabs | Where-Object { $_.url -match '/d2l/le/content/' })
    $onContent = $content.Count -gt 0
    $named = @($content | Where-Object { $_.title -match [regex]::Escape($Course) }).Count -gt 0

    if ($code -eq 0 -and $onContent) {
        $passed++
        $note = if ($named) { "" } else { " (tab title doesn't mention $Course; check pixel log)" }
        $results += "trial ${i}: PASS$note"
        Write-Host "trial ${i}: PASS$note" -ForegroundColor Green
    } else {
        $why = @()
        if ($code -ne 0) { $why += "exit code $code" }
        if (-not $onContent) { $why += "no D2L content page open" }
        $results += "trial ${i}: FAIL ($($why -join ', '))"
        Write-Host "trial ${i}: FAIL ($($why -join ', '))" -ForegroundColor Red
    }
}

Write-Host ""
$results | ForEach-Object { Write-Host $_ }
Write-Host "$passed/$Trials passed" -ForegroundColor Yellow
if ($Trials -lt 5) { Write-Host "Fewer than 5 trials ran, so this is not a complete M4 result." -ForegroundColor Yellow }
if ($passed -ge 3) { Write-Host "M4 done-when met (3/5 or better)." -ForegroundColor Green }
