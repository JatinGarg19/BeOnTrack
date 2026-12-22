# Builds BeOnTrack.exe in the project folder with the C# compiler that ships with Windows (.NET Framework 4).
# Nothing is downloaded. Run:  .\scripts\build_exe.ps1
$ErrorActionPreference = 'Stop'

$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) { $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe' }
if (-not (Test-Path $csc)) { throw 'C# compiler not found. Turn on .NET Framework 4 in Windows Features.' }

$source = Join-Path $root 'tools\launcher\BeOnTrackLauncher.cs'
$icon = Join-Path $root 'frontend\public\favicon.ico'
$out = Join-Path $root 'BeOnTrack.exe'

# Write the project folder into a temporary copy of the source.
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('BeOnTrackLauncher_' + [Guid]::NewGuid().ToString('N') + '.cs')
(Get-Content $source -Raw).Replace('__PROJECT_DIR__', $root.TrimEnd('\') + '\') | Set-Content $tmp -Encoding utf8

try {
    $cscArgs = @('/nologo', '/target:winexe', '/optimize+', "/out:$out", '/reference:System.Windows.Forms.dll')
    if (Test-Path $icon) { $cscArgs += "/win32icon:$icon" }
    & $csc @cscArgs $tmp
    if ($LASTEXITCODE -ne 0) { throw "Build failed (csc exit code $LASTEXITCODE)." }
} finally {
    Remove-Item $tmp -ErrorAction SilentlyContinue
}

Write-Host "Built $out"
