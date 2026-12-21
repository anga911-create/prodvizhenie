@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Gruzy parser
:loop
"venv\Scripts\python.exe" -m gruzy zapusk
echo.
echo Parser stopped. Restart in 30 sec, close the window to exit.
timeout /t 30
goto loop
