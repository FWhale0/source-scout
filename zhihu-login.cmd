@echo off
setlocal
set PYTHONUTF8=1
"%~dp0.venv\Scripts\xhs.exe" login --source zhihu
if errorlevel 1 pause
