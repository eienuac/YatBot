@echo off
rem YatBot baslatici: once GitHub'dan guncellemeleri alir, sonra botu ve siteyi baslatir.
cd /d %~dp0
echo YatBot guncellemeleri kontrol ediliyor...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0guncelle.ps1"
call "%~dp0calistir.bat"
