# ═══════════════════════════════════════════════════════════════════
#  ClipAI — Script de Inicialização
# ═══════════════════════════════════════════════════════════════════

Write-Host ""
Write-Host "  ✂️  ClipAI — Cortes Inteligentes de YouTube" -ForegroundColor Magenta
Write-Host "  ─────────────────────────────────────────────" -ForegroundColor DarkGray
Write-Host ""

# Verify Python
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Host "  ❌ Python não encontrado. Instale Python 3.10+ e tente novamente." -ForegroundColor Red
    exit 1
}

$pythonVersion = python --version 2>&1
Write-Host "  ✅ $pythonVersion" -ForegroundColor Green

# Verify FFmpeg
$ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $ffmpeg) {
    Write-Host "  ❌ FFmpeg não encontrado!" -ForegroundColor Red
    Write-Host "     Instale: winget install Gyan.FFmpeg" -ForegroundColor Yellow
    Write-Host "     Ou baixe em: https://ffmpeg.org/download.html" -ForegroundColor Yellow
    exit 1
}
Write-Host "  ✅ FFmpeg encontrado" -ForegroundColor Green

# Move to project root
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

# Create directories
New-Item -ItemType Directory -Force -Path "downloads" | Out-Null
New-Item -ItemType Directory -Force -Path "clips"     | Out-Null

# Install dependencies
Write-Host ""
Write-Host "  📦 Instalando dependências..." -ForegroundColor Cyan
pip install -r backend/requirements.txt -q
if ($LASTEXITCODE -ne 0) {
    Write-Host "  ❌ Erro ao instalar dependências." -ForegroundColor Red
    exit 1
}
Write-Host "  ✅ Dependências instaladas" -ForegroundColor Green

# Load .env to show which key is configured
if (Test-Path ".env") {
    Write-Host "  ✅ .env encontrado com configurações" -ForegroundColor Green
} else {
    Write-Host "  ⚠️  Arquivo .env não encontrado!" -ForegroundColor Yellow
    Write-Host "     Crie o arquivo .env com: GROQ_API_KEY=sua_chave_aqui" -ForegroundColor Yellow
}

# Start server
Write-Host ""
Write-Host "  🚀 Iniciando servidor..." -ForegroundColor Cyan
Write-Host "  ─────────────────────────────────────────────" -ForegroundColor DarkGray
Write-Host ""
Write-Host "  🌐 Interface:  http://localhost:8000/app" -ForegroundColor White
Write-Host "  📖 API Docs:   http://localhost:8000/docs" -ForegroundColor White
Write-Host ""
Write-Host "  Pressione Ctrl+C para parar o servidor" -ForegroundColor DarkGray
Write-Host ""

# Run FastAPI with uvicorn
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
