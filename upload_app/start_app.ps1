# Starts the whole upload app - web page + API - as ONE server on ONE address.
# Usage:  .\upload_app\start_app.ps1           then open http://localhost:8010
#         .\upload_app\start_app.ps1 -Build    rebuild the web page first (after UI code changes)
# The page is built once (npm run build -> frontend\out); the Python backend serves it and /api/...

param(
    [int]$Port = 8010,   # 8000 is used by another program on this PC
    [switch]$Build,
    [switch]$Reload
)

$appDir = $PSScriptRoot                         # ...\upload_app
$frontend = Join-Path $appDir "frontend"
$outIndex = Join-Path $frontend "out\index.html"

if ($Build -or -not (Test-Path $outIndex)) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Error "npm not found - install Node.js to build the web page."
        exit 1
    }
    Push-Location $frontend
    try {
        if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
            Write-Host "Installing the web page packages (one time only) ..."
            & npm install
            if ($LASTEXITCODE -ne 0) { Write-Error "npm install failed."; exit 1 }
        }
        Write-Host "Building the web page (npm run build) ..."
        & npm run build
        if ($LASTEXITCODE -ne 0) { Write-Error "npm run build failed."; exit 1 }
    }
    finally {
        Pop-Location
    }
}

Write-Host ""
Write-Host "Open http://localhost:$Port" -ForegroundColor Green
Write-Host "(stop with Ctrl+C)"
Write-Host ""

$backendArgs = @{ Port = $Port }
if ($Reload) { $backendArgs.Reload = $true }
& (Join-Path $appDir "run_backend.ps1") @backendArgs
exit $LASTEXITCODE
