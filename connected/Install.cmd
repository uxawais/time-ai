@echo off
setlocal
title Daily Tracker - Setup
if not exist "%~dp0app\python.exe" (
  echo Extract the entire ZIP first, then run Install.cmd.
  pause
  exit /b 1
)
"%~dp0app\python.exe" "%~dp0app\install.py"
if errorlevel 1 (
  pause
  exit /b 1
)
echo Setup complete.
pause
