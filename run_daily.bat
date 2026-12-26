@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

if not exist "logs" mkdir "logs"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "TODAY=%%i"
set "LOG_FILE=logs\daily_%TODAY%.log"

echo ============================================================ >> "%LOG_FILE%"
echo [%DATE% %TIME%] Memulai pipeline AutoKreator... >> "%LOG_FILE%"
echo ============================================================ >> "%LOG_FILE%"

if not exist ".venv\Scripts\python.exe" (
    echo [Error] Virtual environment .venv tidak ditemukan. Jalankan instalasi terlebih dahulu. >> "%LOG_FILE%"
    echo [Error] Virtual environment .venv tidak ditemukan.
    exit /b 1
)

".venv\Scripts\python.exe" main.py >> "%LOG_FILE%" 2>&1
set "EXIT_CODE=%ERRORLEVEL%"

echo [%DATE% %TIME%] Selesai dengan exit code: %EXIT_CODE% >> "%LOG_FILE%"
exit /b %EXIT_CODE%