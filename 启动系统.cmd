@echo off
chcp 65001 >nul
title SeekDB 智能图书馆
wsl.exe -d Ubuntu-24.04 -- bash -c "cd ~/seekdb-labs/library-system && ./start.sh"
pause
