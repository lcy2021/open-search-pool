# Local stack: Docker Postgres/Redis + host API/dashboard.
# Usage: .\scripts\dev.ps1 [deps|api|dashboard|all]
param(
    [ValidateSet("all", "deps", "api", "dashboard")]
    [string]$Target = "all"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root

function Get-DotEnv([string]$Key) {
    $line = Get-Content (Join-Path $Root ".env") -ErrorAction Stop |
        Where-Object { $_ -match "^\s*$Key\s*=" } |
        Select-Object -First 1
    if (-not $line) { throw "Missing $Key in .env" }
    return ($line -split "=", 2)[1].Trim()
}

function Start-Deps {
    Write-Host "Starting Postgres and Redis..."
    docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres redis
    $deadline = (Get-Date).AddMinutes(2)
    do {
        $pgId = docker compose -f docker-compose.yml -f docker-compose.dev.yml ps -q postgres
        $rdId = docker compose -f docker-compose.yml -f docker-compose.dev.yml ps -q redis
        $pg = if ($pgId) { docker inspect --format "{{.State.Health.Status}}" $pgId 2>$null } else { "" }
        $rd = if ($rdId) { docker inspect --format "{{.State.Health.Status}}" $rdId 2>$null } else { "" }
        if ($pg -eq "healthy" -and $rd -eq "healthy") {
            Write-Host "Postgres :5432 and Redis :6379 are ready."
            return
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    Write-Warning "Deps may still be starting. Check: docker compose ps"
}

function Start-Api {
    $password = Get-DotEnv "POSTGRES_PASSWORD"
    $db = Get-DotEnv "POSTGRES_DB"
    $user = Get-DotEnv "POSTGRES_USER"
    $env:DATABASE_URL = "postgresql://${user}:${password}@127.0.0.1:5432/${db}"
    $env:REDIS_URL = "redis://127.0.0.1:6379/0"
    $env:ENVIRONMENT = "development"

    if (-not (Test-Path (Join-Path $Root ".venv"))) {
        Write-Host "Creating .venv..."
        python -m venv .venv
    }
    $python = Join-Path $Root ".venv\Scripts\python.exe"
    $pip = Join-Path $Root ".venv\Scripts\pip.exe"
    & $pip install -e ".[dev]" -q
    Write-Host "API http://127.0.0.1:8000/docs"
    & $python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
}

function Start-Dashboard {
    $Dash = Join-Path $Root "dashboard"
    Set-Location $Dash
    $env:BACKEND_URL = "http://127.0.0.1:8000"
    if (-not (Test-Path (Join-Path $Dash "node_modules"))) {
        Write-Host "Installing dashboard dependencies..."
        npm install
    }
    Write-Host "Dashboard http://127.0.0.1:3000"
    npm run dev
}

switch ($Target) {
    "deps" { Start-Deps }
    "api" { Start-Api }
    "dashboard" { Start-Dashboard }
    "all" {
        Start-Deps
        Write-Host "Opening API and dashboard in new terminals..."
        Start-Process powershell -ArgumentList "-NoExit", "-File", $PSCommandPath, "api"
        Start-Sleep -Seconds 2
        Start-Process powershell -ArgumentList "-NoExit", "-File", $PSCommandPath, "dashboard"
        Write-Host "API http://127.0.0.1:8000/docs"
        Write-Host "Dashboard http://127.0.0.1:3000"
        Write-Host "Close those windows to stop. Docker deps keep running."
    }
}
