@echo off
REM Starts the backend in a new window and the frontend in this one.
REM   run.bat            open at http://localhost:5173 on this computer only
REM   run.bat --network  also open at http://<this computer's IP>:5173 on the same Wi-Fi or LAN
cd /d "%~dp0"
REM The backend stays private to this computer; other devices reach it through the frontend.
start "JobShield backend" cmd /k "cd backend && ..\.venv\Scripts\python -m flask run --host 127.0.0.1"
cd frontend
if "%1"=="--network" (npm run dev -- --host) else (npm run dev)
