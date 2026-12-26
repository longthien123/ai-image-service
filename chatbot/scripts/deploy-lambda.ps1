# Triển khai chatbot lên AWS Lambda (container arm64 + Function URL xác thực IAM).
#
#   powershell -ExecutionPolicy Bypass -File chatbot/scripts/deploy-lambda.ps1            # build, push, cập nhật
#   powershell -ExecutionPolicy Bypass -File chatbot/scripts/deploy-lambda.ps1 -SkipBuild # chỉ cập nhật cấu hình
#   ... -SkipBuild -Tag v1   # lần đầu, tạo function từ image đã đẩy sẵn với tag v1
#
# Cần: AWS CLI đã đăng nhập (quyền ECR, Lambda, IAM PassRole), Docker Desktop (buildx), chatbot/.env có LLM_*.
# Lần đầu: tạo repo ECR, function và Function URL. Các lần sau: đẩy image mới + cập nhật biến môi trường.

param(
    [string]$Region = 'ap-southeast-1',
    [string]$FunctionName = 'ah-prod-chatbot',
    [string]$Repository = 'auctionhub/chatbot',
    [string]$RoleName = 'ah-prod-lambda-ai',
    [int]$MemoryMb = 3008,
    [int]$TimeoutSec = 90,
    [string]$Tag = (Get-Date -Format 'yyyyMMdd-HHmmss'),
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Invoke-Aws { & aws @args; if ($LASTEXITCODE -ne 0) { throw "aws $($args -join ' ') failed" } }
# Chạy aws chỉ để kiểm tra có tồn tại không: PowerShell 5.1 coi stderr của lệnh ngoài là lỗi dừng khi ErrorAction=Stop.
function Test-Aws {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & aws @args 2>&1 | Out-Null; return ($LASTEXITCODE -eq 0) } finally { $ErrorActionPreference = $old }
}

# --- Biến môi trường cho Lambda: lấy LLM_* và secret từ chatbot/.env ---
$envFile = Join-Path $root '.env'
if (-not (Test-Path $envFile)) { throw 'Thiếu chatbot/.env (cần LLM_BASE_URL, LLM_MODEL, LLM_API_KEY).' }
$dotenv = @{}
foreach ($line in Get-Content $envFile -Encoding UTF8) {
    $t = $line.Trim()
    if ($t -eq '' -or $t.StartsWith('#') -or -not $t.Contains('=')) { continue }
    $i = $t.IndexOf('=')
    $dotenv[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim().Trim('"')
}
foreach ($k in 'LLM_BASE_URL', 'LLM_MODEL', 'LLM_API_KEY') {
    if (-not $dotenv[$k]) { throw "chatbot/.env thiếu $k" }
}
$vars = [ordered]@{
    LLM_BASE_URL        = $dotenv['LLM_BASE_URL']
    LLM_MODEL           = $dotenv['LLM_MODEL']
    LLM_API_KEY         = $dotenv['LLM_API_KEY']
    LLM_JSON_MODE       = $(if ($dotenv['LLM_JSON_MODE']) { $dotenv['LLM_JSON_MODE'] } else { 'true' })
    LLM_TIMEOUT_SECONDS = $(if ($dotenv['LLM_TIMEOUT_SECONDS']) { $dotenv['LLM_TIMEOUT_SECONDS'] } else { '30' })
    CACHE_HMAC_SECRET   = $(if ($dotenv['CACHE_HMAC_SECRET'] -and $dotenv['CACHE_HMAC_SECRET'] -ne 'change-me') { $dotenv['CACHE_HMAC_SECRET'] } else { [guid]::NewGuid().ToString('N') })
}
if ($dotenv['ADMIN_TOKEN']) { $vars['ADMIN_TOKEN'] = $dotenv['ADMIN_TOKEN'] }
$envJsonPath = Join-Path $env:TEMP 'chatbot-lambda-env.json'
[System.IO.File]::WriteAllText($envJsonPath, (@{ Variables = $vars } | ConvertTo-Json -Compress), (New-Object System.Text.UTF8Encoding $false))

try {
    $account = (aws sts get-caller-identity --query Account --output text).Trim()
    $registry = "$account.dkr.ecr.$Region.amazonaws.com"
    $image = "$registry/${Repository}:$Tag"
    $roleArn = "arn:aws:iam::${account}:role/$RoleName"

    # --- ECR + build/push ---
    if (-not (Test-Aws ecr describe-repositories --repository-names $Repository --region $Region)) {
        Invoke-Aws ecr create-repository --repository-name $Repository --region $Region --image-scanning-configuration scanOnPush=true --query repository.repositoryUri --output text
    }
    if (-not $SkipBuild) {
        # Tính sẵn embedding tài liệu bằng .venv trên máy (xem docker/lambda.Dockerfile).
        $python = Join-Path $root '.venv\Scripts\python.exe'
        if (-not (Test-Path $python)) { throw 'Thiếu chatbot/.venv (xem README) để tính sẵn embedding.' }
        $cache = Join-Path $root 'build\embed-cache.npz'
        Remove-Item $cache -ErrorAction SilentlyContinue
        $env:CHATBOT_EMBED_CACHE = $cache; $env:CHATBOT_EMBED_CACHE_WRITE = '1'
        $env:MODELS_DIR = Join-Path $root 'models'; $env:STORE_BACKEND = 'memory'; $env:CHATBOT_DOCS_DIR = ''
        $env:LLM_BASE_URL = 'http://unused'; $env:LLM_MODEL = 'unused'; $env:LLM_API_KEY = 'unused'
        & $python -c "from chatbot_core import build_pipeline, ingest, load_config; r = ingest(build_pipeline(load_config('auctionhub/project.yaml'))); print('cached', r.chunks, 'chunks')"
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $cache)) { throw 'Không tạo được build/embed-cache.npz' }
        foreach ($k in 'CHATBOT_EMBED_CACHE', 'CHATBOT_EMBED_CACHE_WRITE', 'LLM_BASE_URL', 'LLM_MODEL', 'LLM_API_KEY') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }

        # Qua cmd: pipe của PowerShell 5.1 thêm ký tự lạ vào mật khẩu, ECR trả 400 Bad Request.
        cmd /c "aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $registry"
        if ($LASTEXITCODE -ne 0) { throw 'docker login ECR failed' }
        docker buildx build --platform linux/arm64 --provenance=false -f docker/lambda.Dockerfile -t $image --push .
        if ($LASTEXITCODE -ne 0) { throw 'docker build/push failed' }
    }

    # --- Function ---
    if (-not (Test-Aws lambda get-function --function-name $FunctionName --region $Region)) {
        # -SkipBuild lần đầu: dùng image đã có trên ECR với tag -Tag.
        Invoke-Aws lambda create-function --function-name $FunctionName --region $Region --package-type Image `
            --code ImageUri=$image --role $roleArn --architectures arm64 --memory-size $MemoryMb --timeout $TimeoutSec `
            --environment "file://$envJsonPath" --description 'AuctionHub chatbot (FastAPI + Lambda Web Adapter)' `
            --query FunctionArn --output text
        Invoke-Aws lambda wait function-active-v2 --function-name $FunctionName --region $Region
    } else {
        if (-not $SkipBuild) {
            Invoke-Aws lambda update-function-code --function-name $FunctionName --region $Region --image-uri $image --query LastUpdateStatus --output text
            Invoke-Aws lambda wait function-updated-v2 --function-name $FunctionName --region $Region
        }
        Invoke-Aws lambda update-function-configuration --function-name $FunctionName --region $Region `
            --memory-size $MemoryMb --timeout $TimeoutSec --environment "file://$envJsonPath" --query LastUpdateStatus --output text
        Invoke-Aws lambda wait function-updated-v2 --function-name $FunctionName --region $Region
    }

    # --- Function URL (AWS_IAM: chỉ BE có quyền lambda:InvokeFunctionUrl mới gọi được) ---
    $url = $null
    if (Test-Aws lambda get-function-url-config --function-name $FunctionName --region $Region) {
        $url = (aws lambda get-function-url-config --function-name $FunctionName --region $Region --query FunctionUrl --output text).Trim()
    } else {
        $url = (aws lambda create-function-url-config --function-name $FunctionName --region $Region --auth-type AWS_IAM --query FunctionUrl --output text).Trim()
    }
    Write-Host ''
    Write-Host "Xong. Image: $image" -ForegroundColor Green
    Write-Host "Function URL: $url" -ForegroundColor Green
    Write-Host "Đặt CHATBOT_SERVICE_URL=$($url.TrimEnd('/')) trong task definition của BE." -ForegroundColor Yellow
} finally {
    Remove-Item $envJsonPath -ErrorAction SilentlyContinue
}
