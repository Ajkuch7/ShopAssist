$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
$frontend = Join-Path $root 'frontend'

Set-Location $root

if (-not (Test-Path $python)) {
    Write-Host 'Creating Python virtual environment...' -ForegroundColor Cyan
    if (Get-Command py -ErrorAction SilentlyContinue) {
        py -3.12 -m venv $venv
    }
    elseif (Get-Command python -ErrorAction SilentlyContinue) {
        python -m venv $venv
    }
    else {
        throw "Python 3.12 is required. Install it from https://www.python.org/downloads/ and retry."
    }
}

if (-not (Test-Path (Join-Path $root '.env'))) {
    Copy-Item (Join-Path $root '.env.example') (Join-Path $root '.env')
    Write-Host 'Created .env from .env.example' -ForegroundColor Cyan
}

Write-Host 'Installing/updating Python dependencies...' -ForegroundColor Cyan
& $python -m pip install --upgrade pip
& $python -m pip install -r (Join-Path $root 'requirements.txt')

if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    Write-Host 'Installing frontend dependencies...' -ForegroundColor Cyan
    Push-Location $frontend
    npm install
    Pop-Location
}

if (-not (Test-Path (Join-Path $frontend '.env'))) {
    Set-Content -Path (Join-Path $frontend '.env') -Value 'VITE_API_URL=http://127.0.0.1:8000' -Encoding utf8
}

Write-Host 'Preparing synthetic database...' -ForegroundColor Cyan
& $python -m app.db.seed

if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Write-Host 'Checking Ollama models...' -ForegroundColor Cyan
    ollama pull qwen2.5:7b
    ollama pull nomic-embed-text
    Write-Host 'Preparing RAG data...' -ForegroundColor Cyan
    & $python -m app.rag.ingest
}
else {
    Write-Warning "Ollama was not found. Install it from https://ollama.com/download and run 'ollama pull qwen2.5:7b' plus 'ollama pull nomic-embed-text'."
}

Write-Host 'Starting ShopAssist...' -ForegroundColor Cyan

Start-Process -FilePath $python `
    -ArgumentList '-m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000' `
    -WorkingDirectory $root

Start-Process -FilePath 'npm.cmd' `
    -ArgumentList 'run dev -- --host=127.0.0.1 --port=5173' `
    -WorkingDirectory $frontend

Start-Sleep -Seconds 3
Start-Process 'http://127.0.0.1:5173'

Write-Host 'ShopAssist API: http://127.0.0.1:8000'
Write-Host 'ShopAssist UI:  http://127.0.0.1:5173'
Write-Host 'Health check:   http://127.0.0.1:8000/health'
Write-Host 'Logs:           logs/shopassist.log'
