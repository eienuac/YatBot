@echo off
rem Baglanti teshisi: hangi veri kaynagi calisiyor? Gizli bilgi yazdirmaz.
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
.venv\Scripts\python teshis.py
pause
