@echo off
chcp 65001 >nul
cd /d "%~dp0"
wsl.exe -d Ubuntu-24.04 -- bash ./check_env.sh
pause
