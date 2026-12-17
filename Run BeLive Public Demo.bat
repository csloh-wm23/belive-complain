@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Install Python 3 first, then open this launcher again.
  pause
  exit /b 1
)
echo BeLive local dashboard. Keep this window open while you use the website.
echo This launcher does not start the WhatsApp gateway or configure Meta.
python -B server.py %*
if errorlevel 1 (
  echo If port 8877 is already in use, check the existing BeLive window.
  if "%~1"=="" pause
  exit /b 1
)
