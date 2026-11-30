@echo off
rem Sadece web sitesini baslatir (Telegram botu olmadan). Bildirimler icin baslat.bat kullan.
cd /d %~dp0
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0guncelle.ps1"
if not exist .venv (
    py -m venv .venv
)
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt
if not exist .env copy .env.example .env >nul
start "" http://localhost:8000
.venv\Scripts\python web.py
pause
