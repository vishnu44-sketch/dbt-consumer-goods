# Runs the full demo, one step after the other:
#   Excel files -> column check (report + mail) -> Oracle BRONZE (BRZ_*) -> dbt SILVER (SLV_*) -> dbt GOLD (DIM_/FCT_/RPT_)
#   -> dbt docs -> dbt tests -> results -> OpenMetadata (only if it is running) -> dbt docs website
#
# Usage:  .\run_demo.ps1                   full demo, uses the Excel files already in input_data\
#         .\run_demo.ps1 -NoDocs           do not open the dbt docs website at the end
#         .\run_demo.ps1 -NoOpenMetadata   do not send the test results to OpenMetadata
#
# This script never creates the Excel files. To create them (again), run separately:
#         .venv\Scripts\python.exe scripts\generate_excel.py
#
# If PowerShell blocks the script:  powershell -ExecutionPolicy Bypass -File .\run_demo.ps1

param([switch]$NoDocs, [switch]$NoOpenMetadata)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$runDbt = Join-Path $root "run_dbt.ps1"
$env:PYTHONUNBUFFERED = "1"      # show Python / dbt output line by line
Set-Location $root

$script:summary = @()
$demoClock = [System.Diagnostics.Stopwatch]::StartNew()

function Write-Banner($n, $text) {
    Write-Host ""
    Write-Host ("=" * 72) -ForegroundColor Cyan
    Write-Host " STEP $n - $text" -ForegroundColor Cyan
    Write-Host ("=" * 72) -ForegroundColor Cyan
}

# Runs a program, shows its output live and keeps a copy of the text.
function Invoke-Logged([string]$exe, [string[]]$arguments) {
    $lines = New-Object System.Collections.Generic.List[string]
    $oldPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"   # stderr lines must not stop the script
    try {
        & $exe @arguments 2>&1 | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $line = $_.Exception.Message }
            else { $line = "$_" }
            Write-Host $line
            $lines.Add($line)
        }
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $oldPref
    }
    return @{ Code = $code; Text = ($lines -join "`n") }
}

# Runs a program once more if Oracle could not be reached (DPY-6005). Returns the exit code.
function Invoke-WithRetry([string]$exe, [string[]]$arguments) {
    $r = Invoke-Logged $exe $arguments
    if ($r.Code -ne 0 -and $r.Text -match "DPY-6005") {
        Write-Host ""
        Write-Host "Oracle could not be reached (DPY-6005). Waiting 10 seconds, then trying once more ..." -ForegroundColor Yellow
        Start-Sleep -Seconds 10
        $r = Invoke-Logged $exe $arguments
    }
    return $r.Code
}

function Get-DbtArgs([string[]]$dbtArgs) {
    return @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $runDbt) + $dbtArgs
}

# Runs one demo step with a banner and timing.
#   -StopOnFail : stop the whole demo when the step fails
#   -stopNote   : extra line shown under the STOPPED message
function Invoke-Step($n, $text, [string]$exe, [string[]]$arguments, [switch]$StopOnFail, [string]$failNote, [string]$stopNote) {
    Write-Banner $n $text
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    # run_dbt.ps1 sends test results to OpenMetadata by itself after "test" / "build".
    # Inside the demo that is switched off: only step 8 sends them (no double push).
    $oldNoOm = $env:DBT_NO_OPENMETADATA
    $env:DBT_NO_OPENMETADATA = "1"
    try { $code = Invoke-WithRetry $exe $arguments }
    finally { $env:DBT_NO_OPENMETADATA = $oldNoOm }
    $secs = [math]::Round($clock.Elapsed.TotalSeconds, 1)
    if ($code -eq 0) {
        $status = "OK"
        Write-Host ("Step $n done in {0} s" -f $secs) -ForegroundColor Green
    }
    else {
        $status = "FAILED (exit code $code)"
        if ($failNote) { $status = $failNote }
        Write-Host ("Step $n finished with exit code $code after {0} s" -f $secs) -ForegroundColor Yellow
    }
    $script:summary += New-Object PSObject -Property ([ordered]@{ Step = $n; Task = $text; Result = $status; Seconds = $secs })
    if ($code -ne 0 -and $StopOnFail) {
        Write-Host ""
        Write-Host "STOPPED: step $n failed. Fix the problem shown above and run .\run_demo.ps1 again." -ForegroundColor Red
        if ($stopNote) { Write-Host $stopNote -ForegroundColor Red }
        Show-Summary
        exit 1
    }
}

# Sends the dbt results to OpenMetadata. This step can never stop or fail the demo:
# when OpenMetadata (Docker) is not running it is only marked as skipped.
function Invoke-OpenMetadataStep($n, $text) {
    Write-Banner $n $text
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $pushScript = Join-Path $root "openmetadata\push_to_openmetadata.ps1"
    $status = "OK"
    try {
        if (-not (Test-Path $pushScript)) {
            Write-Host "Not found: $pushScript"
            $status = "skipped (push script not found)"
        }
        else {
            $r = Invoke-Logged "powershell" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $pushScript)
            if ($r.Text -match "OpenMetadata is not running - skipped") { $status = "skipped (OpenMetadata not running)" }
            elseif ($r.Code -ne 0) { $status = "not sent - see the messages above (demo not affected)" }
        }
    }
    catch {
        Write-Host "Could not send to OpenMetadata: $($_.Exception.Message)" -ForegroundColor Yellow
        $status = "not sent - see the messages above (demo not affected)"
    }
    $secs = [math]::Round($clock.Elapsed.TotalSeconds, 1)
    if ($status -eq "OK") { Write-Host ("Step $n done in {0} s" -f $secs) -ForegroundColor Green }
    else { Write-Host ("Step ${n}: $status ({0} s)" -f $secs) -ForegroundColor Yellow }
    $script:summary += New-Object PSObject -Property ([ordered]@{ Step = $n; Task = $text; Result = $status; Seconds = $secs })
}

function Show-Summary {
    Write-Host ""
    Write-Host ("=" * 72) -ForegroundColor Cyan
    Write-Host (" SUMMARY - total time {0} s" -f [math]::Round($demoClock.Elapsed.TotalSeconds, 1)) -ForegroundColor Cyan
    Write-Host ("=" * 72) -ForegroundColor Cyan
    $script:summary | Format-Table -AutoSize | Out-String | Write-Host
}

# ---------------------------------------------------------------------------
# Checks before starting
# ---------------------------------------------------------------------------
if (-not (Test-Path $python)) {
    Write-Host "Python not found: $python" -ForegroundColor Red
    Write-Host "Create it once:  py -3.12 -m venv .venv ;  .venv\Scripts\python.exe -m pip install -r requirements.txt"
    exit 1
}
if (-not (Test-Path (Join-Path $root ".env"))) {
    Write-Host "The file .env (Oracle login) is missing in $root" -ForegroundColor Red
    exit 1
}

$excelFiles = @("products", "distributors", "production_batches", "inventory", "sales_orders") |
    ForEach-Object { Join-Path $root "input_data\$_.xlsx" }
$missingFiles = @($excelFiles | Where-Object { -not (Test-Path $_) })
if ($missingFiles.Count -gt 0) {
    Write-Host "These Excel files are missing:" -ForegroundColor Red
    $missingFiles | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
    Write-Host "Create them first:  .venv\Scripts\python.exe scripts\generate_excel.py"
    exit 1
}

# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------
Invoke-Step 1 "Check the Oracle connection" $python @("scripts\test_connection.py") -StopOnFail

# Compares the columns of every file with the BRZ_* tables; nothing is loaded if one is missing.
# Writes an Excel report to logs\precheck\ and mails it (or saves the mail in logs\mail\).
Invoke-Step 2 "Check files against the database (columns)" $python @("scripts\precheck_files.py") -StopOnFail -stopNote "Nothing was loaded. A mail with the report was sent / saved (see the Mail line above)."

Invoke-Step 3 "Load the Excel files into BRONZE tables (BRZ_*), bad rows included" $python @("scripts\load_excel_to_bronze.py") -StopOnFail

# New BRZ_ tables (not described in models\bronze\sources.yml) are registered as dbt sources in
# models\bronze\_auto_sources.yml, so dbt and the Rules page of the upload app know them.
# Never stops the demo: if Oracle cannot be reached the existing file is kept.
Write-Host ""
Write-Host "Registering new BRZ_ tables as dbt sources (models\bronze\_auto_sources.yml) ..." -ForegroundColor Cyan
try { $null = Invoke-Logged $python @("scripts\sync_bronze_sources.py") }
catch { Write-Host "New BRZ_ tables were not registered: $($_.Exception.Message)" -ForegroundColor Yellow }

Invoke-Step 4 "dbt run - build SILVER (SLV_*) and GOLD (DIM_/FCT_/RPT_) tables" "powershell" (Get-DbtArgs @("run")) -StopOnFail

# "docs generate" rewrites run_results.json, so it runs BEFORE "dbt test":
# the test results must be the last thing in that file for test_summary.py.
Invoke-Step 5 "dbt docs generate - documentation and lineage" "powershell" (Get-DbtArgs @("docs", "generate"))

# Rules added in the OpenMetadata UI become dbt rule files before the tests run (run_dbt.ps1 does not
# do it inside the demo, because the demo switches its OpenMetadata part off). Never stops the demo.
if (-not $NoOpenMetadata) {
    Write-Host ""
    Write-Host "Reading new rules from OpenMetadata (openmetadata\sync_rules_from_openmetadata.py) ..." -ForegroundColor Cyan
    try { $null = Invoke-Logged $python @("openmetadata\sync_rules_from_openmetadata.py") }
    catch { Write-Host "Rules from OpenMetadata not read: $($_.Exception.Message)" -ForegroundColor Yellow }
}

# Warnings (bronze) and failures must not stop the demo: the summary shows them.
Invoke-Step 6 "dbt test - check BRONZE (warn only), SILVER and GOLD (must pass)" "powershell" (Get-DbtArgs @("test")) -failNote "some tests failed - see the summary"
Write-Host ""
Write-Host "---------------------------- TEST SUMMARY ----------------------------" -ForegroundColor Cyan
& $python (Join-Path $root "scripts\test_summary.py")

Invoke-Step 7 "Results in Oracle - BRONZE vs SILVER and the report tables" $python @("scripts\show_results.py")

# Last step. It never stops the demo; without OpenMetadata it is "skipped (OpenMetadata not running)".
if (-not $NoOpenMetadata) {
    Invoke-OpenMetadataStep 8 "Send dbt test results to OpenMetadata"
}

Show-Summary

if ($NoDocs) {
    Write-Host "Demo finished. Open the dbt docs any time with:  .\run_dbt.ps1 docs serve --port 8081" -ForegroundColor Green
}
else {
    Write-Host "Opening the dbt docs website at http://localhost:8081 . Press Ctrl+C here to stop it." -ForegroundColor Green
    $serveArgs = Get-DbtArgs @("docs", "serve", "--port", "8081")
    & powershell @serveArgs
}
