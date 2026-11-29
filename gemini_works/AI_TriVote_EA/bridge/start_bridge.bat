@echo off
cd /d %~dp0
:loop
python ai_bridge.py
echo Bridge stopped - restarting in 10 seconds (close this window to quit)
timeout /t 10
goto loop
