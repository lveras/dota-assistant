@echo off
cd /d "%~dp0dem_parser"
go build -o ..\bin\dem_parser.exe .
if %ERRORLEVEL% EQU 0 (
    echo [OK] bin\dem_parser.exe compilado com sucesso!
) else (
    echo [ERRO] Falha ao compilar dem_parser.exe. Verifique se o Go esta instalado.
)
