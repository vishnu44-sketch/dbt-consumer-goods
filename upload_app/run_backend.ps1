# Starts only the upload app server (FastAPI) on http://localhost:8010 with the Oracle login from .env.
# It serves the API (/api/...) and the built web page (frontend\out). Normally use .\upload_app\start_app.ps1,
# which builds the page first if needed.
# Usage:  .\upload_app\run_backend.ps1            (add -Reload while developing)
# Optional environment variables: UPLOAD_JWT_SECRET (keeps logins across restarts),
#   UPLOAD_LOG_STORE=memory (no Oracle), UPLOAD_INPUT_DIR, UPLOAD_CORS_ORIGINS.

param(
    [int]$Port = 8010,   # 8000 is used by another program on this PC
    [switch]$Reload
)

$appDir = $PSScriptRoot                      # ...\upload_app
$root = Split-Path -Parent $appDir           # project root (.env, .venv, input_data)

$envFile = Join-Path $root ".env"
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            [Environment]::SetEnvironmentVariable($matches[1], $matches[2].Trim(), "Process")
        }
    }
}
else {
    Write-Warning "No .env found at $envFile - the upload log cannot reach Oracle."
}

$python = Join-Path $root ".venv\Scripts\python.exe"
$uvicornArgs = @("-m", "uvicorn", "backend.main:app", "--app-dir", $appDir, "--host", "127.0.0.1", "--port", $Port)
if ($Reload) { $uvicornArgs += @("--reload", "--reload-dir", $appDir) }

Write-Host "Upload app: http://localhost:$Port  (API docs: http://localhost:$Port/docs)"
& $python @uvicornArgs
exit $LASTEXITCODE
