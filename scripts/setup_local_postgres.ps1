<#
.SYNOPSIS
  Creates the "beontrack" database and its two roles on your existing local Postgres server (default port 5432),
  then points BeOnTrack (app + MCP server) at it.

.DESCRIPTION
  Run this yourself. psql asks for the Postgres superuser password; nothing is stored or printed.
  - Stops without changing anything if a role named beontrack / beontrack_mcp or a database named beontrack
    already exists (use -AllowExisting only to re-run after an earlier successful setup).
  - New random role passwords reach psql through two environment variables set for this call only, never as
    command-line arguments, and are written only to .env (git-ignored).
  - .env is copied to .env.bak-<timestamp> first; the SQLite DATABASE_URL is kept as a comment so you can switch back.
  - Does not change postgresql.conf, pg_hba.conf, the port, the Windows service, the firewall or any other database.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File E:\BeOnTrack\scripts\setup_local_postgres.ps1
#>
param(
  [string]$SuperUser = "postgres",
  [string]$PsqlPath = "C:\Program Files\PostgreSQL\17\bin\psql.exe",
  [int]$Port = 5432,
  [string]$EnvFile = (Join-Path (Split-Path $PSScriptRoot -Parent) ".env"),
  [switch]$AllowExisting
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $PsqlPath)) { throw "psql not found at $PsqlPath. Pass -PsqlPath with the right location." }
if (-not (Test-Path $EnvFile)) { throw ".env not found at $EnvFile. Copy .env.example to .env first." }

function New-Secret {
  $bytes = New-Object byte[] 24
  $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
  $rng.GetBytes($bytes)
  $rng.Dispose()
  return ([Convert]::ToBase64String($bytes) -replace '[+/=]', 'x')   # URL-safe, no quoting needed
}
$appPw = New-Secret
$mcpPw = New-Secret

$psqlArgs = @("-h", "localhost", "-p", $Port, "-U", $SuperUser, "-d", "postgres", "-q", "-v", "ON_ERROR_STOP=1")
if ($AllowExisting) { $psqlArgs += @("-v", "allow_existing=1") }
$psqlArgs += @("-f", (Join-Path $PSScriptRoot "setup_local_postgres.sql"))

Write-Host "Creating the beontrack database and roles on localhost:$Port as '$SuperUser'."
Write-Host "psql will ask for the '$SuperUser' password." -ForegroundColor Cyan
try {
  $env:BEONTRACK_APP_PW = $appPw
  $env:BEONTRACK_MCP_PW = $mcpPw
  & $PsqlPath @psqlArgs
  $code = $LASTEXITCODE
} finally {
  Remove-Item Env:\BEONTRACK_APP_PW, Env:\BEONTRACK_MCP_PW -ErrorAction SilentlyContinue
}
if ($code -ne 0) { throw "psql stopped (exit $code). .env was not changed." }

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
Copy-Item $EnvFile "$EnvFile.bak-$stamp"
$appUrl = "postgresql+psycopg://beontrack:$appPw@localhost:$Port/beontrack"
$mcpUrl = "postgresql://beontrack_mcp:$mcpPw@localhost:$Port/beontrack"

$out = New-Object Collections.Generic.List[string]
$seenApp = $false
$seenMcp = $false
foreach ($line in @(Get-Content $EnvFile)) {
  if ($line -like "DATABASE_URL=sqlite*") { $out.Add("# SQLite (before $stamp): $line"); $out.Add("DATABASE_URL=$appUrl"); $seenApp = $true; continue }
  if ($line -like "DATABASE_URL=*") { $out.Add("DATABASE_URL=$appUrl"); $seenApp = $true; continue }
  if ($line -like "BEONTRACK_MCP_DATABASE_URL=*") { $out.Add("BEONTRACK_MCP_DATABASE_URL=$mcpUrl"); $seenMcp = $true; continue }
  $out.Add($line)
}
if (-not $seenApp) { $out.Add("DATABASE_URL=$appUrl") }
if (-not $seenMcp) { $out.Add("# Used only by the beontrack-postgres MCP server (tools\pg_mcp\server.py)"); $out.Add("BEONTRACK_MCP_DATABASE_URL=$mcpUrl") }
[IO.File]::WriteAllLines($EnvFile, $out, (New-Object Text.UTF8Encoding $false))

Write-Host "Done. $EnvFile now points at Postgres (backup: $EnvFile.bak-$stamp)." -ForegroundColor Green
Write-Host "Next: stop the backend, then from E:\BeOnTrack\backend run  .\.venv\Scripts\python.exe -m app.seed --reset"
