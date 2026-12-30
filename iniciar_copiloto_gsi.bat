@echo off
title Dota 2 Copiloto GSI (Tempo Real)
cd /d c:\dota-assistant
python install_gsi.py
echo.
echo Escolha sua posicao para esta sessao:
echo   1 - Carry (Pos 1) [Padrao]
echo   2 - Mid (Pos 2)
echo   3 - Offlane (Pos 3)
echo   4 - Soft Support (Pos 4)
echo   5 - Hard Support (Pos 5)
echo.
set /p POS="Digite o numero da posicao (Enter = 1): "
if "%POS%"=="" set POS=1
python -m dota_assistant.gsi_copilot --pos %POS%
pause
