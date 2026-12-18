@echo off
cd /d "%~dp0"
if not exist .env copy .env.example .env >nul
 echo Edit .env with your Gemini API key before starting movie jobs.
 docker compose up --build -d
 if errorlevel 1 goto end
 start "" http://localhost:8000
:end
pause
