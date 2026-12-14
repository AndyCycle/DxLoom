@echo off
cd /d "%~dp0"
if defined ARK_KEY_FILE goto model
if defined ARK_API_KEY goto model
python server.py --open %*
goto done
:model
python server.py --open --model doubao-seed-2-0-mini-260428 %*
:done
if errorlevel 1 pause
