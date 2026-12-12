@echo off
chcp 65001 >nul
title 打包 Kimodo 启动器 exe

REM 从 launcher 目录回到包根目录
cd /d "%~dp0.."

echo ======================================
echo    打包 Kimodo启动器.exe
echo ======================================
echo.

REM 优先用包里自带的虚拟环境；没有就用系统 python
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

echo [0/2] 使用解释器: %PY%
"%PY%" -c "import sys; print('        Python', sys.version.split()[0], '->', sys.executable)" 2>nul
if errorlevel 1 (
    echo [错误] 找不到可用的 Python，请先安装 Python 3.10+ 并勾选 Add to PATH。
    pause
    exit /b 1
)

echo [1/2] 检查 PyInstaller...
"%PY%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [缺失] 当前 Python 环境里没有 PyInstaller。
    echo 请先执行这条命令再重试：
    echo     %PY% -m pip install pyinstaller
    pause
    exit /b 1
)

echo [2/2] 开始打包，约 1-3 分钟，请勿关闭窗口...
echo.
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name "Kimodo启动器" --distpath "dist" --workpath "build" --specpath "build" "launcher\kimodo_launcher.py"

if errorlevel 1 (
    echo.
    echo [失败] 打包出错，请把上面的报错发出来。
    pause
    exit /b 1
)

echo.
echo [完成] 已生成 dist\Kimodo启动器.exe
echo 把它拷到 Kimodo 根目录，与 .venv 同级，即可双击使用。
pause