# setup.ps1 — 처음 한 번만: 가상환경 · 패키지 · Ollama 모델 · .env · my_data/
# 실행: powershell -ExecutionPolicy Bypass -File setup.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (!(Test-Path venv)) {
    Write-Host "[1/4] 가상환경 만들기"
    python -m venv venv
}
Write-Host "[2/4] 패키지 설치"
.\venv\Scripts\python.exe -m pip install --upgrade pip -q
.\venv\Scripts\python.exe -m pip install -r requirements.txt -q

Write-Host "[3/4] Ollama 모델 받기"
ollama pull gemma3:4b
ollama pull qwen3-embedding:0.6b
ollama pull llama3.2:3b

Write-Host "[4/4] .env · my_data/ 준비"
if (!(Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host "  .env 를 만들었습니다 → SLACK_BOT_TOKEN · SLACK_APP_TOKEN 을 채우세요."
}
if (!(Test-Path my_data)) {
    New-Item -ItemType Directory my_data | Out-Null
    Write-Host "  my_data/ 를 만들었습니다 → 챔피언 스토리 파일(CSV · JSON · TXT · MD · PDF)을 넣으세요."
}

Write-Host ""
Write-Host "끝. 다음 순서:"
Write-Host "  venv\Scripts\Activate.ps1"
Write-Host "  python build_my_index.py --show"
Write-Host "  python build_my_index.py"
Write-Host "  python bot_graph.py"
Write-Host "  python slack_agent_bot.py"
