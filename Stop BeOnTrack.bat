@echo off
title BeOnTrack - stop
cd /d "%~dp0"
echo  Stopping BeOnTrack (your data is kept)...
docker compose down
echo  Stopped.
ping -n 4 127.0.0.1 >nul
