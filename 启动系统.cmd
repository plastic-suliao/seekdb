@echo off
chcp 65001 >nul
title SeekDB 智能图书馆
setlocal
set "WSLENV=LIBRARY_PYTHON:LIBRARY_MODEL_PATH:LIBRARY_DATA_DIR:%WSLENV%"
set "project=%~dp0."
setlocal EnableDelayedExpansion
if defined LIBRARY_WSL_DISTRO (
    wsl.exe -d !LIBRARY_WSL_DISTRO! --cd "!project!" -- bash ./start.sh
) else (
    wsl.exe --cd "!project!" -- bash ./start.sh
)
set "rc=%errorlevel%"
pause
exit /b %rc%
