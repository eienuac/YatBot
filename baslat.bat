@echo off
cd /d %~dp0
if not exist .venv (
    echo Ilk kurulum yapiliyor...
    py -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
)
if not exist .env (
    copy .env.example .env
    echo .env dosyasi olusturuldu. Icine TELEGRAM_TOKEN yazip tekrar calistir.
    notepad .env
    pause
    exit /b
)
.venv\Scripts\python bot.py
pause
