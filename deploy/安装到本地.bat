@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

rem ── 找一个能用的 Python ───────────────────────────────────────────
set "PY="
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY if exist "..\python\python.exe" set "PY=..\python\python.exe"
if not defined PY if exist "..\..\python\python.exe" set "PY=..\..\python\python.exe"
if not defined PY if exist "..\..\..\python\python.exe" set "PY=..\..\..\python\python.exe"

if not defined PY (
  echo [错误] 没找到 Python。
  echo.
  echo 解决办法二选一：
  echo   1. 把本文件夹放到 Kimodo 根目录下，再双击这个 bat（会自动用 ..\python\python.exe）
  echo   2. 手动在命令行运行：
  echo        python 部署.py --kimodo-root "你的 Kimodo 根目录"
  echo.
  pause
  exit /b 1
)

rem ── 目标 Kimodo 根目录：默认是本文件夹的上一级 ───────────────────────
if "%~1"=="" (
  set "ROOT=%CD%\.."
) else (
  set "ROOT=%~1"
)

echo ============================================================
echo   Kimodo demo 增强补丁 - 部署
echo   目标根目录: %ROOT%
echo   使用 Python: %PY%
echo ============================================================
echo.

"%PY%" "部署.py" --kimodo-root "%ROOT%" --dry-run
if errorlevel 1 (
  echo.
  echo 预演失败，未改动任何文件。
  pause
  exit /b 1
)

echo.
echo ------------------------------------------------------------
echo  上面是预演结果，还没有改动任何文件。
echo  确认后会先备份同名文件（.bak_升级前_时间戳）再覆盖。
echo ------------------------------------------------------------
set "GO="
set /p "GO=确认执行？输入 Y 回车继续，直接回车退出: "
if /i not "%GO%"=="Y" (
  echo.
  echo 已取消，没有改动任何文件。
  pause
  exit /b 0
)

echo.
"%PY%" "部署.py" --kimodo-root "%ROOT%"
echo.
pause