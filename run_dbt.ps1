# Runs any dbt command with the Oracle login from .env.
# Usage:  .\run_dbt.ps1 run      .\run_dbt.ps1 test      .\run_dbt.ps1 docs generate
#
# After "run" or "build" a RUN SUMMARY is printed (scripts\run_summary.py): one row per table
# with New / Changed / Removed / Same rows. To switch it off:  $env:DBT_NO_SUMMARY = "1"
#
# After "test" or "build" the test results are sent to OpenMetadata automatically
# (openmetadata\push_to_openmetadata.ps1). When OpenMetadata is not running this is only skipped.
# It never changes the dbt exit code. To switch it off:  $env:DBT_NO_OPENMETADATA = "1"
#
# Before "test" or "build" the rules added in the OpenMetadata UI are turned into dbt rule files
# (openmetadata\sync_rules_from_openmetadata.py). It never stops dbt; the same switch turns it off.

$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$summaryScript = Join-Path $root "scripts\run_summary.py"
$runResults = Join-Path $root "dbt_project\target\run_results.json"
$pushScript = Join-Path $root "openmetadata\push_to_openmetadata.ps1"
$syncRulesScript = Join-Path $root "openmetadata\sync_rules_from_openmetadata.py"

Get-Content (Join-Path $root ".env") | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2].Trim(), "Process")
    }
}

# The dbt command is the first argument that is not a flag (run, build, test, docs, ...).
$command = $args | Where-Object { -not "$_".StartsWith("-") } | Select-Object -First 1
$withSummary = ($command -eq "run" -or $command -eq "build") -and ($env:DBT_NO_SUMMARY -ne "1")
$withPush = ($command -eq "test" -or $command -eq "build") -and ($env:DBT_NO_OPENMETADATA -ne "1")

$since = $null
$oldStamp = $null
if ($withSummary) {
    # Oracle time when the run starts (the Oracle clock is not the local clock).
    try {
        $mark = & $python $summaryScript --mark 2>$null
        if ($LASTEXITCODE -eq 0 -and "$mark" -match '^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}') { $since = "$mark".Trim() }
    }
    catch { $since = $null }
}
# To notice when dbt stops before writing new results (then there is nothing to summarise or send).
$hadResults = Test-Path $runResults
if ($hadResults) { $oldStamp = (Get-Item $runResults).LastWriteTimeUtc }

# Before "test" / "build": rules added in the OpenMetadata UI become dbt rule files, so this run tests them.
# Nothing here can stop dbt (the script prints one line when OpenMetadata is not running).
if ($withPush -and (Test-Path $syncRulesScript)) {
    try { & $python $syncRulesScript }
    catch { Write-Host "Rules from OpenMetadata not read: $($_.Exception.Message)" }
}

Push-Location (Join-Path $root "dbt_project")
try {
    & (Join-Path $root ".venv\Scripts\dbt.exe") @args --profiles-dir .
    $code = $LASTEXITCODE
}
finally {
    Pop-Location
}

# Did dbt write a new run_results.json in dbt_project\target?
$newResults = $false
if (Test-Path $runResults) {
    $newResults = (-not $hadResults) -or ((Get-Item $runResults).LastWriteTimeUtc -ne $oldStamp)
}

if ($withSummary -and $hadResults -and -not $newResults) {
    Write-Host ""
    Write-Host "RUN SUMMARY: dbt stopped before running any table (no new results) - see the message above."
    $withSummary = $false
}
if ($withSummary) {
    try {
        if ($since) { & $python $summaryScript --since $since }
        else { & $python $summaryScript }
    }
    catch { Write-Host "Run summary could not be shown: $($_.Exception.Message)" }
}

# After "test" / "build": send the new test results to OpenMetadata (pass, warn or fail - all are sent).
# Nothing here can change the dbt exit code.
if ($withPush -and $newResults) {
    Write-Host ""
    Write-Host ("=" * 72)
    Write-Host " Sending test results to OpenMetadata ..."
    Write-Host ("=" * 72)
    $pushResult = "NOT sent - see the messages above"
    try {
        if (-not (Test-Path $pushScript)) {
            $pushResult = "skipped (not found: $pushScript)"
        }
        else {
            $pushSkipped = $false
            & powershell -NoProfile -ExecutionPolicy Bypass -File $pushScript 2>&1 | ForEach-Object {
                if ($_ -is [System.Management.Automation.ErrorRecord]) { $line = $_.Exception.Message }
                else { $line = "$_" }
                if ($line -match "OpenMetadata is not running - skipped") { $pushSkipped = $true }
                Write-Host $line
            }
            $pushCode = $LASTEXITCODE
            if ($pushSkipped) { $pushResult = "skipped (OpenMetadata is not running)" }
            elseif ($pushCode -eq 0) { $pushResult = "sent - see http://localhost:8585" }
        }
    }
    catch { Write-Host "Could not send to OpenMetadata: $($_.Exception.Message)" }
    Write-Host ""
    Write-Host "OpenMetadata: test results $pushResult. (dbt exit code $code is not changed by this.)"
}
elseif ($withPush) {
    Write-Host ""
    Write-Host "OpenMetadata: nothing sent - dbt wrote no new results in dbt_project\target."
}
exit $code
