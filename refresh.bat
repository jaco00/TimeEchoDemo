@echo off
setlocal
cd /d "%~dp0"
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  if exist "C:\Users\jack\AppData\Local\Programs\Python\Python315\python.exe" set "PY=C:\Users\jack\AppData\Local\Programs\Python\Python315\python.exe"
)
if not defined PY (
  echo [ERROR] Python not found. Please install Python 3.
  pause
  exit /b 2
)
%PY% refresh.py %*
echo.
pause
