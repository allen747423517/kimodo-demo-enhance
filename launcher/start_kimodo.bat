@echo off
chcp 65001 >nul
title Kimodo 一键启动器

cd /d "%~dp0"

echo ======================================
echo    Kimodo 一键启动器
echo ======================================
echo.

REM 检查虚拟环境是否存在
if not exist ".venv\Scripts\python.exe" (
    echo [错误] 未找到虚拟环境！
    echo 请确认 .venv 文件夹在当前目录下。
    pause
    exit /b 1
)

echo [启动] 正在启动 Kimodo 启动器...
echo.

REM 启动 Python 启动器
".venv\Scripts\python.exe" "kimodo_launcher.py"

if errorlevel 1 (
    echo.
    echo [错误] 启动失败！
    pause
    exit /b 1
)
