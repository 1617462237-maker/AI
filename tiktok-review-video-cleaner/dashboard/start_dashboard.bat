@echo off
cd /d "%~dp0"
set "PY=%USERPROFILE%\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if exist "%PY%" (
  "%PY%" server.py
) else (
  python server.py
)
pause
