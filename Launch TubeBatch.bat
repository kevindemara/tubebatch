@echo off
title TubeBatch - 1080p YouTube Bulk Downloader
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Setting up TubeBatch Python environment for first launch...
    python -m venv .venv
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\pip.exe install -r requirements.txt
)

.venv\Scripts\python.exe run.py
if errorlevel 1 (
    echo.
    echo TubeBatch exited with an error. Press any key to close.
    pause >nul
)
