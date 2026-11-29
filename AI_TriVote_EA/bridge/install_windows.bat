@echo off
rem Windows VPS: needs Python 3.9+ and Node.js 20+ (https://nodejs.org) installed first
cd /d %~dp0
call npm install -g @openai/codex @anthropic-ai/claude-code @google/gemini-cli
if not exist config.json copy config.example.json config.json
echo.
echo Done. Log in once:  codex login   ^|  claude  (then /login)  ^|  gemini  (Sign in with Google)
echo Then run:  python ai_bridge.py --check   and   start_bridge.bat
pause
