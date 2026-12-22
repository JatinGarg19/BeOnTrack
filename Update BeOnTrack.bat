@echo off
title BeOnTrack - update and build
cd /d "%~dp0"
rem Pull the latest code, refresh the database scripts, run the tests, rebuild Docker and the shareable zip.
rem Options are passed through, for example:  "Update BeOnTrack.bat" -SkipTests
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\update_and_build.ps1" %*
echo.
pause
