@echo off
cd /d %~dp0
python -m pip install -r requirements.txt
python -m playwright install chromium
if not exist config.json copy config.example.json config.json
echo.
echo Done. Now edit config.json (bridge_dir) and run login.bat
pause
