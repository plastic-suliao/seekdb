@echo off
chcp 65001 >nul
setlocal
set "WSLENV=LIBRARY_PYTHON:LIBRARY_MODEL_PATH:LIBRARY_DATA_DIR:%WSLENV%"
set "project=%~dp0."
setlocal EnableDelayedExpansion
if defined LIBRARY_WSL_DISTRO (
    wsl.exe -d !LIBRARY_WSL_DISTRO! --cd "!project!" -- bash ./check_env.sh
) else (
    wsl.exe --cd "!project!" -- bash ./check_env.sh
)
set "rc=%errorlevel%"
pause
exit /b %rc%
