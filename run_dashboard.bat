@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [Error] Virtual environment .venv tidak ditemukan.
    echo Buat terlebih dahulu dengan: python -m venv .venv
    pause
    exit /b 1
)

".venv\Scripts\python.exe" dashboard.py --open
pause