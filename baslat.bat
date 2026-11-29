@echo off
cd /d %~dp0
if not exist .venv (
    echo Ilk kurulum yapiliyor...
    py -m venv .venv
)
echo Kutuphaneler kontrol ediliyor...
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt
if not exist .env (
    copy .env.example .env
    echo .env dosyasi olusturuldu. Icine TELEGRAM_TOKEN yazip tekrar calistir.
    notepad .env
    pause
    exit /b
)
.venv\Scripts\python bot.py
pause
