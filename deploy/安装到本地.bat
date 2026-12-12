@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

echo ============================================================
echo   Kimodo demo 增强补丁 - 部署
echo ============================================================
echo.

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
  echo 请手动在命令行运行：
  echo     python 部署.py --kimodo-root "你的 Kimodo 根目录"
  echo.
  pause
  exit /b 1
)

rem ── 目标 Kimodo 根目录 ─────────────────────────────────────────────
rem 无参数时提示输入/拖入；本补丁包不能放在 Kimodo 根目录里面。
if "%~1"=="" (
  echo 请把「另一台电脑上 Kimodo 的根目录」拖到本窗口，然后回车。
  echo （就是包含 kimodo 和 python 两个文件夹的那一层，例如 D:\Kimodo）
  echo.
  set "ROOT="
  set /p "ROOT=路径: "
) else (
  set "ROOT=%~1"
)

rem 拖进来的路径会带一对英文双引号，去掉
if defined ROOT set "ROOT=%ROOT:"=%"

if not defined ROOT (
  echo.
  echo 没有输入路径，已退出，没有改动任何文件。
  pause
  exit /b 1
)

echo.
echo ============================================================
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
echo 部署结束。请重启 Kimodo，打开页面看「可视化」标签里有没有「界面语言」。
pause