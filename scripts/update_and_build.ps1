# Updates BeOnTrack from GitHub and rebuilds everything, in one go:
#   1. checks the tools (git, Docker, Python venv)
#   2. puts your uncommitted changes aside (git stash)
#   3. fetches origin and merges origin/main into the current branch
#   4. puts your changes back
#   5. installs any new backend packages
#   6. regenerates the database scripts (db/init/*.sql)
#   7. runs the backend tests
#   8. rebuilds and restarts the app in Docker, waits until it answers
#   9. builds BeOnTrack.exe and the shareable zip (dist\BeOnTrack.zip)
# It stops at the first problem and says what to do; nothing is committed or pushed.
#
# Usage, from the repository folder (or double-click "Update BeOnTrack.bat"):
#   .\scripts\update_and_build.ps1                # everything
#   .\scripts\update_and_build.ps1 -SkipTests     # faster: no test run
#   .\scripts\update_and_build.ps1 -NoPull        # rebuild only, no git
#   .\scripts\update_and_build.ps1 -NoZip         # no exe/zip at the end
#   .\scripts\update_and_build.ps1 -ResetData     # also wipe the Docker database and reload the demo data (asks first)
param(
    [switch]$SkipTests,
    [switch]$NoPull,
    [switch]$NoZip,
    [switch]$ResetData
)
# Native tools (git, docker) write progress to stderr; with "Stop" Windows PowerShell 5.1 would treat that as an error.
# Every step checks $LASTEXITCODE instead.
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
$started = Get-Date
$step = 0

function Step([string]$text) {
    $script:step++
    Write-Host ""
    Write-Host ("[{0}] {1}" -f $script:step, $text) -ForegroundColor Cyan
}
function Ok([string]$text) { Write-Host "    OK  $text" -ForegroundColor Green }
function Info([string]$text) { Write-Host "        $text" }
function Stop-With([string]$text) {
    Write-Host ""
    Write-Host "STOPPED: $text" -ForegroundColor Red
    exit 1
}
function Test-Docker { docker info *> $null; return ($LASTEXITCODE -eq 0) }

Write-Host "BeOnTrack: update and build" -ForegroundColor White
Write-Host "Folder: $root"

# --- 1. Tools ------------------------------------------------------------------
Step "Checking tools"
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Stop-With "git is not installed." }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Stop-With "Docker is not installed (Docker Desktop)." }
$py = Join-Path $root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
    Info "No Python environment yet: creating backend\.venv"
    $base = Get-Command py -ErrorAction SilentlyContinue
    if ($base) { & py -3.12 -m venv (Join-Path $root 'backend\.venv') } else { & python -m venv (Join-Path $root 'backend\.venv') }
    if (-not (Test-Path $py)) { Stop-With "Could not create backend\.venv. Install Python 3.12 and try again." }
}
if (-not (Test-Path '.env')) { Info ".env is missing: Start BeOnTrack.bat creates it on first start, or copy .env.example to .env." }
Ok "git, Docker and Python are available"

# --- 2-4. Pull --------------------------------------------------------------------
if ($NoPull) {
    Step "Skipping git (-NoPull)"
} else {
    if (Test-Path (Join-Path $root '.git\MERGE_HEAD')) { Stop-With "A merge is already in progress. Finish it (git commit) or cancel it (git merge --abort) first." }
    $branch = (git rev-parse --abbrev-ref HEAD).Trim()

    Step "Putting your uncommitted changes aside"
    $dirty = git status --porcelain
    $stashed = $false
    if ($dirty) {
        $label = "update_and_build " + (Get-Date -Format 'yyyy-MM-dd HH:mm')
        git stash push -u -m $label | Out-Null
        if ($LASTEXITCODE -ne 0) { Stop-With "git stash failed; nothing was changed." }
        $stashed = $true
        Ok "saved as stash '$label'"
    } else {
        Ok "no uncommitted changes"
    }

    Step "Getting the latest code from GitHub (origin/main) into '$branch'"
    git fetch origin --prune
    if ($LASTEXITCODE -ne 0) {
        if ($stashed) { git stash pop | Out-Null }
        Stop-With "git fetch failed (network or sign-in). Your changes are back as they were."
    }
    $before = (git rev-parse HEAD).Trim()
    git merge --no-edit origin/main
    if ($LASTEXITCODE -ne 0) {
        $conflicts = git diff --name-only --diff-filter=U
        git merge --abort
        if ($stashed) { git stash pop | Out-Null }
        Stop-With ("The new code conflicts with this branch in: " + ($conflicts -join ', ') + ". The merge was cancelled and your changes are back; resolve it by hand (git merge origin/main).")
    }
    $after = (git rev-parse HEAD).Trim()
    if ($before -eq $after) { Ok "already up to date" } else { Ok ("merged " + (git rev-list --count "$before..$after") + " new commit(s)") }
    if ($branch -ne 'main') {
        git fetch origin main:main *> $null   # keep the local main branch current too (fast-forward only; skipped if it can't)
    }

    if ($stashed) {
        Step "Putting your changes back"
        git stash pop
        if ($LASTEXITCODE -ne 0) {
            $conflicts = git diff --name-only --diff-filter=U
            Stop-With ("Your changes clash with the new code in: " + ($conflicts -join ', ') + ". Fix those files (look for <<<<<<< markers), then run this script again with -NoPull. Your changes are also kept in 'git stash list'.")
        }
        Ok "your changes are back"
    }
}

# --- 5. Packages -------------------------------------------------------------------
Step "Installing backend packages (only new ones download)"
& $py -m pip install -q --disable-pip-version-check -r (Join-Path $root 'backend\requirements.txt')
if ($LASTEXITCODE -ne 0) { Stop-With "pip install failed; see the messages above." }
Ok "backend packages are current"

# --- 6. Database scripts ---------------------------------------------------------
Step "Regenerating the database scripts (db\init\*.sql)"
Push-Location (Join-Path $root 'backend')
& $py -m app.dbscripts generate
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { Stop-With "Generating the database scripts failed; see the messages above." }
Ok "db\init is current"

# --- 7. Tests --------------------------------------------------------------------
if ($SkipTests) {
    Step "Skipping tests (-SkipTests)"
} else {
    Step "Running the backend tests (a few minutes)"
    Push-Location (Join-Path $root 'backend')
    & $py -m pytest -q -p no:cacheprovider
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { Stop-With "Some tests failed (see above). The app was not rebuilt." }
    Ok "all tests passed"
}

# --- 8. Docker ---------------------------------------------------------------------
Step "Rebuilding the app in Docker"
if (-not (Test-Docker)) {
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (-not (Test-Path $desktop)) { Stop-With "Docker is not running and Docker Desktop was not found. Start Docker, then run this again." }
    Info "starting Docker Desktop..."
    Start-Process -FilePath $desktop
    $deadline = (Get-Date).AddMinutes(3)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $deadline) { Stop-With "Docker did not start within 3 minutes. Open Docker Desktop, wait for 'Engine running', then run this again." }
        Start-Sleep -Seconds 3
    }
}
if (-not (Test-Path '.env')) {
    Stop-With ".env is missing. Double-click 'Start BeOnTrack.bat' once (it creates .env with new secrets), then run this again."
}
if ($ResetData) {
    $answer = Read-Host "This DELETES the data in the Docker database and reloads the demo data. Type YES to continue"
    if ($answer -ne 'YES') { Stop-With "Cancelled; nothing was deleted." }
    docker compose down -v
    if ($LASTEXITCODE -ne 0) { Stop-With "docker compose down failed." }
    Ok "Docker database deleted; the demo data loads on start"
}
docker compose up --build -d
if ($LASTEXITCODE -ne 0) { Stop-With "docker compose up failed; see the messages above." }
Info "waiting for the app to answer..."
$deadline = (Get-Date).AddMinutes(3)
$up = $false
while ((Get-Date) -lt $deadline) {
    try {
        Invoke-WebRequest -UseBasicParsing -Uri 'http://localhost:8080/api/cycles/current' -TimeoutSec 5 | Out-Null
        $up = $true
    } catch {
        if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 401) { $up = $true }  # 401 = up, asking for sign-in
    }
    if ($up) { break }
    Start-Sleep -Seconds 3
}
if (-not $up) {
    docker compose logs backend --tail 30
    Stop-With "The app did not answer within 3 minutes (backend log above)."
}
Ok "BeOnTrack is running at http://localhost:8080"

# --- 9. Exe and zip ------------------------------------------------------------------
if ($NoZip) {
    Step "Skipping exe and zip (-NoZip)"
} else {
    Step "Building BeOnTrack.exe and the shareable zip"
    & (Join-Path $PSScriptRoot 'build_exe.ps1')
    if (-not $?) { Stop-With "Building BeOnTrack.exe failed." }
    & (Join-Path $PSScriptRoot 'package.ps1')
    if (-not $?) { Stop-With "Building the zip failed." }
    Ok "share dist\BeOnTrack.zip"
}

$mins = [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
Write-Host ""
Write-Host "Done in $mins min. Open http://localhost:8080" -ForegroundColor Green
if (-not $NoPull) { Write-Host "Nothing was committed or pushed: review with 'git status' and commit when ready." }
