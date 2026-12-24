# Chạy chatbot AuctionHub trên máy local (không cần Docker).
#
#   powershell -ExecutionPolicy Bypass -File chatbot/scripts/run-local.ps1
#
# - Đọc chatbot/.env (nếu có), rồi điền giá trị mặc định cho local.
# - LLM_BASE_URL trống (chưa có key Viettel) -> tự chạy LLM giả lập ở cổng 9000.
# - Service lắng nghe ở http://localhost:8002 (trang thử: /, API: POST /v1/chat).

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$envFile = Join-Path $root '.env'
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile -Encoding UTF8) {
        $t = $line.Trim()
        if ($t -eq '' -or $t.StartsWith('#') -or -not $t.Contains('=')) { continue }
        $i = $t.IndexOf('=')
        $name = $t.Substring(0, $i).Trim()
        $value = $t.Substring($i + 1).Trim().Trim('"')
        if ($value -ne '') { Set-Item -Path "Env:$name" -Value $value }
    }
}

function Set-Default($name, $value) {
    if (-not (Test-Path "Env:$name") -or (Get-Item "Env:$name").Value -eq '') {
        Set-Item -Path "Env:$name" -Value $value
    }
}

Set-Default 'PORT' '8002'
Set-Default 'CHATBOT_CONFIG' 'auctionhub/project.yaml'
Set-Default 'MODELS_DIR' (Join-Path $root 'models')
Set-Default 'TRUST_USER_ID_HEADER' 'true'
Set-Default 'STORE_BACKEND' 'memory'
Set-Default 'CACHE_BACKEND' 'memory'
Set-Default 'RATELIMIT_BACKEND' 'memory'
Set-Default 'PYTHONIOENCODING' 'utf-8'
if (-not [System.IO.Path]::IsPathRooted($env:MODELS_DIR)) {
    $env:MODELS_DIR = (Resolve-Path (Join-Path $root $env:MODELS_DIR)).Path
}

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Host 'Chưa có .venv. Chạy trước:' -ForegroundColor Yellow
    Write-Host '  py -3.13 -m venv chatbot/.venv'
    Write-Host '  chatbot/.venv/Scripts/pip install -e "chatbot/packages/chatbot-core[all]" -e chatbot/service pytest'
    exit 1
}
if (-not (Test-Path (Join-Path $env:MODELS_DIR 'multilingual-e5-small'))) {
    Write-Host "Chưa có model trong $env:MODELS_DIR, đang tải..." -ForegroundColor Yellow
    & (Join-Path $root '.venv\Scripts\chatbot.exe') download-models --target $env:MODELS_DIR
}

$fake = $null
if (-not $env:LLM_BASE_URL) {
    Write-Host 'LLM_BASE_URL trống -> dùng LLM giả lập (scripts/fake_llm.py, cổng 9000).' -ForegroundColor Yellow
    $fake = Start-Process -FilePath $python -ArgumentList 'scripts/fake_llm.py', '9000' -PassThru -NoNewWindow
    $env:LLM_BASE_URL = 'http://127.0.0.1:9000/v1'
    $env:LLM_MODEL = 'fake'
    $env:LLM_API_KEY = 'x'
} else {
    Write-Host "LLM: $env:LLM_BASE_URL (model $env:LLM_MODEL)" -ForegroundColor Green
}

try {
    & $python -m uvicorn chatbot_service.app:app --host 127.0.0.1 --port $env:PORT
} finally {
    if ($fake -and -not $fake.HasExited) { Stop-Process -Id $fake.Id -Force }
}
