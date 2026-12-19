@echo off
setlocal
cd /d "%~dp0"
python run_vbios_studio.py %*
if %errorLevel% neq 0 (
    echo.
    echo [ERROR] NVIDIA VBIOS Studio exited with code %errorLevel%.
    pause
)
