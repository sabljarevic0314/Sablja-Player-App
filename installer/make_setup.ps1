# Build dist\SabljaPlayer-Setup.exe from the built folder.   .\build.ps1   then   .\installer\make_setup.ps1
# Needs NSIS: makensis on PATH, or the portable NSIS unpacked into installer\tools.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
if (-not (Test-Path "$root\dist\SabljaPlayer\SabljaPlayer.exe")) { throw "Run .\build.ps1 first." }
$mk = (Get-Command makensis -ErrorAction SilentlyContinue).Source
if (-not $mk) { $mk = (Get-ChildItem "$PSScriptRoot\tools" -Recurse -Filter makensis.exe -ErrorAction SilentlyContinue | Select-Object -First 1).FullName }
if (-not $mk) { throw "makensis not found: install NSIS from https://nsis.sourceforge.io/Download" }
$ver = (Select-String -Path "$root\player\__init__.py" -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Push-Location $PSScriptRoot
try {
    & $mk /V2 "/DAPP_VERSION=$ver" SabljaPlayer.nsi
    if ($LASTEXITCODE -ne 0) { throw "makensis failed ($LASTEXITCODE)" }
} finally { Pop-Location }
$out = "$root\dist\SabljaPlayer-Setup.exe"
Write-Host ("Done: {0} ({1:N0} MB), version {2}" -f $out, ((Get-Item $out).Length / 1MB), $ver) -ForegroundColor Green
