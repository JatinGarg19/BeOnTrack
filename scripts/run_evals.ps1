# Runs the BeOnTrack evals. Usage, from the repo root:
#   .\scripts\run_evals.ps1                      # offline: pytest (API tests + eval harness) - free, run on every change
#   .\scripts\run_evals.ps1 -Provider claude     # live Claude run with the LLM judge (costs money; needs ANTHROPIC_API_KEY or `ant auth login`)
#   .\scripts\run_evals.ps1 -Provider ollama     # live local model (set OLLAMA_MODEL); the judge still uses Claude unless -NoJudge
#   .\scripts\run_evals.ps1 -Provider claude -Only AP-06,AP-34 -Variant pilot
param(
    [ValidateSet("offline", "claude", "ollama")] [string]$Provider = "offline",
    [string]$Variant = "baseline",
    [string]$Only = "",
    [int]$Reps = 1,
    [switch]$NoJudge,
    [switch]$Resume
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Python venv not found at $py" }

if ($Provider -eq "offline") {
    Push-Location (Join-Path $root "backend")
    try { & $py -m pytest -q; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
    & $py (Join-Path $root "evals\run_evals.py") --provider fake --variant offline
    exit $LASTEXITCODE
}

$evalArgs = @((Join-Path $root "evals\run_evals.py"), "--provider", $Provider, "--variant", $Variant, "--reps", $Reps)
if ($Only) { $evalArgs += @("--only", $Only) }
if ($NoJudge) { $evalArgs += @("--judge", "off") }
if ($Resume) { $evalArgs += "--resume" }
& $py @evalArgs
exit $LASTEXITCODE
