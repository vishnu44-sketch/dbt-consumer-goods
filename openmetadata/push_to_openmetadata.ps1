# Sends the latest dbt results (models, lineage, test results) to OpenMetadata.
# Run it after dbt (run_demo.ps1 does this as its last step).
#
# Usage:  .\push_to_openmetadata.ps1            normal run: fast way, only the test results (about 1.5 minutes)
#         .\push_to_openmetadata.ps1 -Full      full way: models, lineage, tests and results (about 3-4 minutes)
#         .\push_to_openmetadata.ps1 -Refresh   full way, and also read the table list / columns from Oracle again
#
# The fast way (push_results_fast.py) is used when nothing but the results changed. When it is
# not possible (new or deleted dbt test, new table) or fails, the full way is done automatically.
# After a change in the dbt models or descriptions run it once with -Full.
#
# When OpenMetadata (or Docker) is not running, it prints
# "OpenMetadata is not running - skipped" and ends without an error.

param([switch]$Refresh, [switch]$Full)

$here = $PSScriptRoot
$root = Split-Path $here -Parent
$target = Join-Path $root "dbt_project\target"
$tools = Join-Path $here "om_tools.py"
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }
$env:PYTHONUNBUFFERED = "1"

function Skip-Run([string]$why) {
    Write-Host "OpenMetadata is not running - skipped ($why)."
    Write-Host "To start it:  cd D:\vishnu\openmetadata ; docker compose up -d   (then wait a few minutes)"
    exit 0
}

# --- Is OpenMetadata there? -------------------------------------------------
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Skip-Run "Docker is not installed" }
try {
    $resp = Invoke-WebRequest -Uri "http://localhost:8591/api/v1/system/version" -UseBasicParsing -TimeoutSec 8
    if ($resp.StatusCode -ne 200) { Skip-Run "http://localhost:8591 answered $($resp.StatusCode)" }
}
catch { Skip-Run "http://localhost:8591 does not answer" }
$running = ""
try { $running = (docker inspect -f "{{.State.Running}}" openmetadata_ingestion 2>$null | Select-Object -First 1) } catch { $running = "" }
if ("$running".Trim() -ne "true") { Skip-Run "the container openmetadata_ingestion is not running" }

foreach ($f in "manifest.json", "catalog.json", "run_results.json") {
    if (-not (Test-Path (Join-Path $target $f))) {
        Write-Host "Missing $(Join-Path $target $f) - run dbt first (.\run_demo.ps1)."
        exit 1
    }
}

# The test results to send. Normally dbt_project\target\run_results.json. When the flow skipped its last
# "dbt test" (all rules are BRONZE rules, scripts\bronze_gate.py test), the results of the BRONZE check
# were saved for this step. They are used only while they are NEWER than target\run_results.json,
# so a dbt test run by hand afterwards always wins.
$resultsFile = Join-Path $target "run_results.json"
$savedResults = Join-Path $root "logs\bronze_gate\push_run_results.json"
if ((Test-Path $savedResults) -and ((Get-Item $savedResults).LastWriteTimeUtc -gt (Get-Item $resultsFile).LastWriteTimeUtc)) {
    $resultsFile = $savedResults
    $env:OM_RUN_RESULTS = $savedResults
    Write-Host "Test results: those of the BRONZE check of this run ($savedResults)."
}

# --- 1. Tables from Oracle (only when needed) -------------------------------
Write-Host "1/3  Tables in OpenMetadata"
$need = [bool]$Refresh
if (-not $need) {
    & $python $tools registered
    if ($LASTEXITCODE -ne 0) { $need = $true }
}
if ($need) {
    Write-Host "     Reading the table list and columns from Oracle ..."
    & (Join-Path $here "run_ingestion.ps1") oracle_metadata.yml
    if ($LASTEXITCODE -ne 0) { Write-Host "The Oracle ingestion failed (see above)."; exit 1 }
}

# --- 2. Fast way: only the test results --------------------------------------
$sent = $false
if (-not $Full -and -not $need) {
    Write-Host ""
    Write-Host "2/3  Sending the test results (fast way)"
    & $python (Join-Path $here "push_results_fast.py")
    if ($LASTEXITCODE -eq 0) { $sent = $true }
    elseif ($LASTEXITCODE -eq 2) { Write-Host "     The fast way is not possible this time - doing the full push instead." }
    else { Write-Host "     The fast way did not work - doing the full push instead." }
}

# --- 2. Full way: dbt files -> OpenMetadata ----------------------------------
if (-not $sent) {
    Write-Host ""
    Write-Host "2/3  Sending dbt models, lineage and test results"
    docker exec -u root openmetadata_ingestion rm -rf /tmp/dbt_cg | Out-Null
    docker exec openmetadata_ingestion mkdir -p /tmp/dbt_cg | Out-Null
    # A rule on one column is sent with its column, so OpenMetadata hangs it on that column: a COPY
    # of manifest.json with the column names (dbt's own file is not changed). No copy = the file as it is.
    $manifest = Join-Path $target "manifest.json"
    $withColumns = Join-Path $target "manifest_openmetadata.json"
    if (Test-Path $withColumns) { Remove-Item $withColumns -Force }
    & $python (Join-Path $here "manifest_with_columns.py") $withColumns
    if (Test-Path $withColumns) { $manifest = $withColumns }
    docker cp $manifest "openmetadata_ingestion:/tmp/dbt_cg/manifest.json" | Out-Null
    docker cp (Join-Path $target "catalog.json") "openmetadata_ingestion:/tmp/dbt_cg/catalog.json" | Out-Null
    if (Test-Path $withColumns) { Remove-Item $withColumns -Force }
    docker cp $resultsFile "openmetadata_ingestion:/tmp/dbt_cg/run_results.json" | Out-Null
    & (Join-Path $here "run_ingestion.ps1") dbt_metadata.yml
    $code = $LASTEXITCODE
    docker exec -u root openmetadata_ingestion rm -rf /tmp/dbt_cg | Out-Null
    if ($code -ne 0) { Write-Host "The dbt ingestion failed (see above)."; exit 1 }

    # The incremental models read their own table ({{ this }}), so the dbt ingestion adds an arrow
    # from a table to the same table. Those arrows are removed here. This never stops the push.
    try { & $python (Join-Path $here "remove_self_lineage.py") }
    catch { Write-Host "     Self-lineage arrows not checked: $($_.Exception.Message)" }

    # Test cases of dbt tests that no longer exist (deleted or renamed) are removed. This never stops the push.
    try { & $python (Join-Path $here "remove_old_tests.py") }
    catch { Write-Host "     Old test cases not checked: $($_.Exception.Message)" }
}

# The rules that are in OpenMetadata now are remembered (rules_seen_in_openmetadata.json): only a rule
# that was seen there can later count as "deleted in OpenMetadata". This never stops the push.
try { & $python (Join-Path $here "sync_rules_from_openmetadata.py") --seen }
catch { Write-Host "     Rules in OpenMetadata not remembered: $($_.Exception.Message)" }

# The failed RECORDS of the failed tests (the first 50 per test) go to their test cases. This never stops the push.
try { & $python (Join-Path $here "push_failed_rows.py") }
catch { Write-Host "     Failed rows not sent: $($_.Exception.Message)" }

# --- 3. Result table --------------------------------------------------------
Write-Host ""
Write-Host "3/3  Business rule results as OpenMetadata shows them"
& $python $tools rules
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host ""
Write-Host "Done. Open http://localhost:8591 -> Explore -> service oracle_consumer_goods -> a table -> Data Observability."
exit 0
