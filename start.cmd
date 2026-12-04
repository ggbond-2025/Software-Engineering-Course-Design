@echo off
setlocal
cd /d "%~dp0"
python start.py
set "result=%errorlevel%"
if not "%result%"=="0" pause
exit /b %result%
