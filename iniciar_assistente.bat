@echo off
title Dota 2 AI Assistant (Painel Web + Ollama Local)
cd /d c:\dota-assistant

echo Verificando se o Ollama local esta ativo...
curl -s http://127.0.0.1:11434/api/tags >nul 2>&1
if %errorlevel% neq 0 (
    echo Iniciando Ollama Local (Vulkan RX 9070 XT)...
    start "Ollama Local" cmd /c "set OLLAMA_VULKAN=1 && set OLLAMA_KEEP_ALIVE=15m && set OLLAMA_CONTEXT_LENGTH=6144 && C:\Users\lucia\AppData\Local\AMD\AI_Bundle\Ollama\ollama.exe serve"
    timeout /t 5 /nobreak >nul
)

echo Iniciando painel web em http://127.0.0.1:8765 (Rede local / Celular: porta 8765) ...
start "" http://127.0.0.1:8765
python -m uvicorn dota_assistant.web_app:app --host 0.0.0.0 --port 8765
pause
