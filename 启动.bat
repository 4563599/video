@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "runtime\installed.txt" goto start
powershell -NoProfile -ExecutionPolicy Bypass -File "app\install.ps1"
if errorlevel 1 (
  pause
  exit /b 1
)
:start
start "" "runtime\Scripts\pythonw.exe" "app\main.py" %*
