@echo off
setlocal EnableDelayedExpansion
title BeOnTrack
cd /d "%~dp0"

echo.
echo  ==========================================
echo   BeOnTrack - starting with Docker
echo  ==========================================
echo.

rem --- 1. Docker must be installed -------------------------------------------
where docker >nul 2>&1
if errorlevel 1 (
    echo  Docker is not installed. Install Docker Desktop from https://www.docker.com/products/docker-desktop/
    goto :fail
)

rem --- 2. Start Docker Desktop if the engine is not running ------------------
docker info >nul 2>&1
if not errorlevel 1 goto :dockerready
echo  Starting Docker Desktop...
if not exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
    echo  Could not find Docker Desktop. Start it yourself, then run this file again.
    goto :fail
)
start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
set /a tries=0
:waitdocker
ping -n 4 127.0.0.1 >nul
docker info >nul 2>&1
if not errorlevel 1 goto :dockerready
set /a tries+=1
if !tries! geq 60 (
    echo  Docker did not start within 3 minutes. Open Docker Desktop, wait until it says "Engine running", then try again.
    goto :fail
)
goto :waitdocker
:dockerready
echo  Docker is running.

rem --- 3. Create .env with random secrets on first run -----------------------
if not exist ".env" (
    echo  First run: creating .env with new random secrets...
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
      "$r = [System.Security.Cryptography.RandomNumberGenerator]::Create();" ^
      "function New-Secret([int]$n) { $b = New-Object byte[] $n; $r.GetBytes($b); [Convert]::ToBase64String($b).TrimEnd('=').Replace('+','-').Replace('/','_') };" ^
      "(Get-Content '.env.example') -replace '^SESSION_SECRET=.*', ('SESSION_SECRET=' + (New-Secret 48)) -replace '^POSTGRES_PASSWORD=.*', ('POSTGRES_PASSWORD=' + (New-Secret 24)) | Set-Content '.env' -Encoding ascii"
    if errorlevel 1 (
        echo  Could not create .env.
        goto :fail
    )
)

rem --- 4. Build and start the containers -------------------------------------
echo  Building and starting containers (the first time takes a few minutes)...
docker compose up --build -d
if errorlevel 1 (
    echo  Docker Compose failed. See the messages above.
    goto :fail
)

rem --- 5. Wait for the app ---------------------------------------------------
echo  Waiting for the app to answer...
set /a tries=0
:waitapp
rem 401 means the backend is up and asking for sign-in, which is what we want
set code=
for /f %%c in ('curl.exe -s -o nul -w "%%{http_code}" http://localhost:8080/api/cycles/current') do set code=%%c
if "!code!"=="401" goto :appready
if "!code!"=="200" goto :appready
set /a tries+=1
if !tries! geq 60 (
    echo  The app did not come up within 2 minutes. Showing the backend log:
    docker compose logs backend --tail 30
    goto :fail
)
ping -n 3 127.0.0.1 >nul
goto :waitapp

:appready
rem --- 6. Check the demo people are there -------------------------------------
rem A new Docker database gets them from db\init\*.sql. A database created by an older version may not have them.
set orgok=
for /f %%r in ('docker compose exec -T backend python -c "from app.db import session; from app.models import User; print('yes' if session().query(User).filter(User.username=='anshul.demo').first() else 'no')"') do set orgok=%%r
if not "!orgok!"=="no" goto :ready
echo.
echo  Note: this Docker database was created by an older version and does not have the demo people
echo  (Amit, Harpreet, Anshul, Prerna, Kaval), so signing in will fail. To start over with fresh demo data,
echo  run these two commands in this folder (this DELETES the data in the Docker database):
echo      docker compose down -v
echo      docker compose up -d
echo.
pause

:ready
rem --- 7. Open the browser ---------------------------------------------------
echo.
echo  BeOnTrack is running at http://localhost:8080
echo  To stop it, double-click "Stop BeOnTrack.bat".
echo.
start "" http://localhost:8080
ping -n 6 127.0.0.1 >nul
exit /b 0

:fail
echo.
pause
exit /b 1
