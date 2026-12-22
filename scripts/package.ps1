# Builds dist\BeOnTrack.zip: everything another person needs to run BeOnTrack with Docker on Windows.
# Includes the app source, Docker files, launchers and BeOnTrack.exe. Leaves out .env (secrets),
# node_modules, .venv, databases, evals, CI and editor settings.
# Run:  .\scripts\package.ps1
$ErrorActionPreference = 'Stop'

$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root

if (-not (Test-Path 'BeOnTrack.exe')) { & (Join-Path $PSScriptRoot 'build_exe.ps1') }

# Tracked files plus new files that git does not ignore - so .env, node_modules, .venv and *.db never get in.
$files = git ls-files -co --exclude-standard
if ($LASTEXITCODE -ne 0) { throw 'git ls-files failed.' }
$skip = '^(\.claude/|\.github/|evals/|\.mcp\.json$|Update BeOnTrack\.bat$|scripts/update_and_build\.ps1$)'  # dev-only files stay out
$files = $files | Where-Object { $_ -notmatch $skip -and (Test-Path -LiteralPath $_ -PathType Leaf) }
if ($files -match '(^|/)\.env$') { throw 'Refusing to package a .env file.' }

$stage = Join-Path ([IO.Path]::GetTempPath()) ('BeOnTrack_pkg_' + [Guid]::NewGuid().ToString('N'))
$app = Join-Path $stage 'BeOnTrack'
try {
    foreach ($f in $files) {
        $dest = Join-Path $app $f
        New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
        Copy-Item -LiteralPath $f -Destination $dest
    }
    Copy-Item 'BeOnTrack.exe' (Join-Path $app 'BeOnTrack.exe')

    @'
BeOnTrack - how to start
========================

1. Install Docker Desktop (once): https://www.docker.com/products/docker-desktop/
   Start it once and finish its setup (it may ask to install WSL 2 and restart).

2. Unzip this folder somewhere, for example C:\BeOnTrack.
   (Unzip it first - do not run it from inside the zip.)

3. Double-click BeOnTrack.exe (or "Start BeOnTrack.bat").
   If Windows says "Windows protected your PC", click More info -> Run anyway.
   The first start takes a few minutes while Docker builds the app.
   Your browser then opens http://localhost:8080 - pick a demo person to sign in:
     Amit Demo / Harpreet Demo   employees (goals, Jira evidence, self-appraisal)
     Anshul Demo                 their manager (team reviews, Jira approvals)
     Prerna Demo                 HR (cycle dashboard, organisation)
     Kaval Demo                  executive (company view)
   The team's demo data is loaded on the first start (a 28-person organisation with some activity).

4. To stop it, double-click "Stop BeOnTrack.bat". Your data is kept.

The app uses synthetic demo data only. The AI features use Claude: set ANTHROPIC_API_KEY
as a Windows environment variable before starting. Without a key the rest of the app works;
for offline stand-in AI answers, change MODEL_PROVIDER=claude to MODEL_PROVIDER=fake in .env.
To use a local model instead, install Ollama, run: ollama pull llama3.1:8b
and set MODEL_PROVIDER=ollama in .env. See README.md for details.
'@ | Set-Content (Join-Path $app 'HOW TO START.txt') -Encoding ascii

    New-Item -ItemType Directory -Force -Path (Join-Path $root 'dist') | Out-Null
    $zip = Join-Path $root 'dist\BeOnTrack.zip'
    if (Test-Path $zip) { Remove-Item $zip }
    Compress-Archive -Path $app -DestinationPath $zip
} finally {
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
}

$size = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host "Built $zip ($size MB, $($files.Count + 2) files)"
