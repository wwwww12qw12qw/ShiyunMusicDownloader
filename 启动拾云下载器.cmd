@echo off
chcp 65001 >nul
title Shiyun Music Downloader
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Please install Python 3.10+ from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
python -c "import requests, mutagen, PIL, qrcode, cryptography, qqmusic_api" >nul 2>nul
if errorlevel 1 (
  echo First run: installing dependencies, please wait...
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Dependency installation failed. Check your network and retry.
    pause
    exit /b 1
  )
)
start "" pythonw "%~dp0app.py"
