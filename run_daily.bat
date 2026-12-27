@echo off
cd /d "C:\Users\Premio\multi-agent-sosmed"

if not exist "logs" mkdir "logs"

echo ================================================== >> "logs\daily_run.log"
echo [%date% %time%] Memulai AutoKreator Pipeline >> "logs\daily_run.log"

call ".venv\Scripts\activate.bat"
python main.py >> "logs\daily_run.log" 2>&1

echo [%date% %time%] Selesai (Exit Code: %errorlevel%) >> "logs\daily_run.log"