@echo off
setlocal
cd /d "%~dp0"
title Multi-Platform LLM Bot

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.11 or newer, then run this file again.
  pause
  exit /b 1
)

python -c "import fastapi, uvicorn" >nul 2>nul
if errorlevel 1 (
  echo Installing Python dependencies...
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
  )
)

if not exist ".env" copy /y ".env.example" ".env" >nul
python -m app.cli dashboard

if errorlevel 1 (
  echo.
  echo The control panel stopped with an error.
  pause
)
