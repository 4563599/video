@echo off
chcp 65001 >nul
cd /d "%~dp0"
runtime\Scripts\python.exe -B build\build.py
pause
