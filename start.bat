@echo off
rem Tipping Point for Windows: double-click this file.
rem The first time, it sets everything up. After that, it just starts the app.
rem To stop the app, close the two windows it opens.
setlocal
cd /d "%~dp0"
title Tipping Point

rem --- 1. The two tools it needs -------------------------------------------
where uv >nul 2>nul
if errorlevel 1 (
  echo.
  echo  uv is not installed. It runs the Python backend.
  echo  Install it: open PowerShell and run   winget install astral-sh.uv
  echo  or see https://docs.astral.sh/uv/ . Then double-click start.bat again.
  goto fail
)
where npm >nul 2>nul
if errorlevel 1 (
  echo.
  echo  Node.js is not installed. It runs the website.
  echo  Install the LTS version from https://nodejs.org . Then double-click start.bat again.
  goto fail
)

rem --- 2. Your API key -----------------------------------------------------
if not exist "backend\.env" (
  copy "backend\.env.example" "backend\.env" >nul
  echo.
  echo  First-time setup: Tipping Point needs your own Anthropic API key.
  echo  Get one at https://console.anthropic.com  ^(Settings, API keys^).
  echo.
  echo  Notepad is opening backend\.env. Paste your key right after
  echo  ANTHROPIC_API_KEY=  with no spaces, then save with Ctrl+S.
  start "" notepad "backend\.env"
  echo.
  echo  When you have saved the file, come back here and
  pause
)
findstr /r /c:"^ANTHROPIC_API_KEY=." "backend\.env" >nul
if errorlevel 1 (
  echo.
  echo  No Anthropic API key found in backend\.env.
  echo  Open that file, paste your key after ANTHROPIC_API_KEY= , save, and run start.bat again.
  goto fail
)

rem --- 3. One-time installs ------------------------------------------------
if not exist "frontend\node_modules" (
  echo.
  echo  Installing the website's packages. This takes a minute, only the first time...
  pushd frontend
  call npm ci
  if errorlevel 1 ( popd & goto fail )
  popd
)
pushd backend
uv sync --quiet
if errorlevel 1 ( popd & goto fail )
popd

rem --- 4. Start both parts, then open the app ------------------------------
curl -s -o nul http://localhost:8000/health && goto frontend
start "Tipping Point - backend (close to stop)" /d "%~dp0backend" cmd /k uv run uvicorn app.main:app --port 8000

:frontend
curl -s -o nul http://localhost:3000 && goto open
start "Tipping Point - frontend (close to stop)" /d "%~dp0frontend" cmd /k npm run dev

echo.
echo  Starting Tipping Point. The app opens in your browser when it is ready...
set /a tries=0
:wait
curl -s -o nul http://localhost:3000 && goto open
set /a tries+=1
if %tries% geq 90 (
  echo  The website did not start within 3 minutes. Look at the frontend window for an error.
  goto fail
)
timeout /t 2 /nobreak >nul
goto wait

:open
start "" http://localhost:3000
exit /b 0

:fail
echo.
pause
exit /b 1
