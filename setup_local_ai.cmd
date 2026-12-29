@echo off
setlocal
cd /d "%~dp0"
python setup_local_ai.py %*
set "result=%errorlevel%"
pause
exit /b %result%
