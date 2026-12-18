@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set "TEMP=%~dp0.cache\tmp"
set "TMP=%~dp0.cache\tmp"
if not exist "%TEMP%" mkdir "%TEMP%"

title OSU! Autonomous Play ^& Real-Time Rhythm Companion

echo =====================================================================
echo    OSU! AUTONOMOUS PLAY ^& REAL-TIME RHYTHM COMPANION
echo    GitHub: https://github.com/ROSHINGUYEN/OSU
echo =====================================================================
echo.

:: 1. Xác định môi trường Python
set "PY_EXE=python"
if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
    echo [OK] Local Python environment.
) else (
    echo [INFO] Sử dụng Python hệ thống: %PY_EXE%
)

:: 2. Kiểm tra tiến trình game osu!
echo.
echo [*] Đang kiểm tra tiến trình game osu!...
tasklist /FI "IMAGENAME eq osu!.exe" 2>NUL | find /I /N "osu!.exe">NUL
if "%ERRORLEVEL%"=="0" (
    echo [OK] Game osu! đang chạy.
) else (
    echo [INFO] osu! chưa chạy. Bạn hãy mở game osu! để bắt đầu chơi nha!
)

:: 3. Khởi chạy Động cơ Osu Gameplay Engine
echo.
echo =====================================================================
echo [*] Đang khởi chạy Osu Gameplay Engine ^& Anti-Ban Stealth...
echo =====================================================================
echo.

"%PY_EXE%" "%~dp0run_osu.py" %*
set "ENGINE_EXIT_CODE=%ERRORLEVEL%"

if %ENGINE_EXIT_CODE% NEQ 0 (
    echo.
    echo [ERROR] Ứng dụng kết thúc với mã lỗi %ENGINE_EXIT_CODE%.
    pause
)

exit /b %ENGINE_EXIT_CODE%
