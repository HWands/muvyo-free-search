@echo off
chcp 65001 >nul
title Muvyo SeedHub 本地求解器
cd /d "%~dp0"
python solver.py --port 8192 %*
echo.
echo 求解器已退出，按任意键关闭窗口...
pause >nul
