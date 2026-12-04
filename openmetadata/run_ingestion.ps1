# Runs one OpenMetadata ingestion workflow inside the openmetadata_ingestion container.
# Usage:  .\run_ingestion.ps1 oracle_metadata.yml
#         .\run_ingestion.ps1 dbt_metadata.yml
#
# Secrets are passed as environment variables only (never on the command line):
#   Oracle login     from ..\.env  (the same file run_dbt.ps1 uses)
#   OM bot token     from D:\vishnu\openmetadata\.env

param([Parameter(Mandatory = $true)][string]$Config)

$here = $PSScriptRoot
$root = Split-Path $here -Parent
$omEnv = "D:\vishnu\openmetadata\.env"
if ($env:OM_ENV_FILE) { $omEnv = $env:OM_ENV_FILE }
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

$names = @()
foreach ($f in @((Join-Path $root ".env"), $omEnv)) {
    if (-not (Test-Path $f)) { Write-Host "Missing file: $f"; exit 1 }
    Get-Content $f | ForEach-Object {
        if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            [Environment]::SetEnvironmentVariable($matches[1], $matches[2].Trim(), "Process")
            $names += $matches[1]
        }
    }
}

# Only this project's tables: the list comes from dbt's manifest.json.
$env:CG_TABLE_FILTER = (& $python (Join-Path $here "om_tools.py") filter | Select-Object -First 1)
if (-not $env:CG_TABLE_FILTER) { Write-Host "Could not build the table filter."; exit 1 }
$names += "CG_TABLE_FILTER"

# Airflow login (only set by airflow\send_run_to_openmetadata.sh, for airflow_metadata.yml).
foreach ($n in @("AIRFLOW_USER", "AIRFLOW_PASSWORD")) {
    if ([Environment]::GetEnvironmentVariable($n, "Process")) { $names += $n }
}

$remote = "/tmp/cg_$Config"
docker cp (Join-Path $here $Config) "openmetadata_ingestion:$remote" | Out-Null

# "-e NAME" without a value passes the variable from this process, so the
# values never appear on the command line.
$envArgs = $names | Sort-Object -Unique | ForEach-Object { "-e"; $_ }
docker exec @envArgs openmetadata_ingestion metadata ingest -c $remote
$code = $LASTEXITCODE
# docker cp creates the file as root, so remove it as root.
docker exec -u root openmetadata_ingestion rm -f $remote | Out-Null
exit $code
