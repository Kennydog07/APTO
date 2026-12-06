@echo off
setlocal EnableExtensions
title AI YouTube Series Factory
cd /d "%~dp0"
echo.
echo  ==============================================
echo    AI YouTube Series Factory - starting up
echo  ==============================================
echo.

rem ---------- 1. Find Python 3.10+ (install it automatically if missing)
set "PY="
where py >nul 2>nul && (py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul && set "PY=py -3")
if not defined PY (
  where python >nul 2>nul && (python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul && set "PY=python")
)
if not defined PY (
  for %%V in (313 312 311 310) do (
    if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" if not defined PY set "PY="%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe""
  )
)
if not defined PY (
  echo  Python is not installed. Installing Python 3.12 now - this happens only once...
  where winget >nul 2>nul
  if errorlevel 1 (
    echo.
    echo  Could not install automatically. Please install Python from
    echo  https://www.python.org/downloads/  ^(tick "Add python.exe to PATH"^)
    echo  then double-click this file again.
    pause
    exit /b 1
  )
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
)
if not defined PY (
  echo  Python was installed but Windows needs a restart of this window.
  echo  Close this window and double-click "Start Factory.bat" again.
  pause
  exit /b 1
)

rem ---------- 2. Private environment for the app's packages
if not exist ".venv\Scripts\python.exe" (
  echo  Setting up the app for the first time ^(2-5 minutes^)...
  %PY% -m venv .venv
  if errorlevel 1 ( echo  Could not create the app environment. & pause & exit /b 1 )
)
set "VPY=.venv\Scripts\python.exe"

rem ---------- 3. Install / update packages only when requirements changed
fc /b requirements.txt ".venv\installed.txt" >nul 2>nul
if errorlevel 1 (
  echo  Installing required packages...
  "%VPY%" -m pip install --upgrade pip >nul
  "%VPY%" -m pip install -r requirements.txt
  if errorlevel 1 ( echo. & echo  Package installation failed. Check your internet connection and try again. & pause & exit /b 1 )
  copy /y requirements.txt ".venv\installed.txt" >nul
)

rem ---------- 4. Check everything and start
"%VPY%" -m factory.check
if errorlevel 2 ( pause & exit /b 1 )
echo.
echo  Opening the dashboard in your browser...
echo  Keep this window open while the Factory is working. Close it to stop.
echo.
"%VPY%" -m factory.app
echo.
echo  The Factory has stopped.
pause
