# Build dist\SabljaPlayer\SabljaPlayer.exe: a folder, not one file, so nothing is unpacked into Temp at each start.
#   .\build.ps1
#   .\build.ps1 -Out dist\new      somewhere else, e.g. while the app in dist is running
# Needs: pip install -r requirements-dev.txt
param([string]$Out = "dist")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$ver = (Select-String -Path player\__init__.py -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "Building Sablja Player $ver"
$py = if (Test-Path .venv-torrent\Scripts\python.exe) { ".venv-torrent\Scripts\python.exe" } `
      elseif (Test-Path .venv\Scripts\python.exe) { ".venv\Scripts\python.exe" } else { "python" }
if ($py -like "*.venv-torrent*") { Write-Host "Including native torrent playback (project-only Python 3.13 runtime)" }

& $py tools\make_icon.py

New-Item -ItemType Directory -Force build | Out-Null
$v = ($ver -split '\.') + '0' -join ', '
@"
VSVersionInfo(ffi=FixedFileInfo(filevers=($v), prodvers=($v)), kids=[
  StringFileInfo([StringTable('040904B0', [StringStruct('CompanyName', 'Sablja'), StringStruct('FileDescription', 'Sablja Player'),
    StringStruct('FileVersion', '$ver'), StringStruct('ProductName', 'Sablja Player'), StringStruct('ProductVersion', '$ver')])]),
  VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"@ | Set-Content build\version.txt -Encoding utf8

& $py -m PyInstaller main.py --noconfirm --clean --onedir --windowed --log-level WARN --name SabljaPlayer `
    --icon "$PWD\assets\icon.ico" --version-file "$PWD\build\version.txt" --specpath build --workpath build\work --distpath $Out `
    --hidden-import libtorrent `
    --add-data "$PWD\assets;assets" --add-data "$PWD\licenses;licenses" --add-binary "$PWD\engine\libmpv-2.dll;engine" `
    --exclude-module mutagen --exclude-module tkinter --exclude-module PIL --exclude-module numpy --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }

# parts of Qt the app does not use
$qt = "$Out\SabljaPlayer\_internal\PySide6"
foreach ($x in "translations", "opengl32sw.dll", "Qt6Pdf.dll", "Qt6Qml*.dll", "Qt6Quick*.dll", "Qt6VirtualKeyboard.dll", "plugins\tls",
               "plugins\networkinformation", "plugins\platforminputcontexts") {
    Get-ChildItem "$qt\$x" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
}
$mb = (Get-ChildItem "$Out\SabljaPlayer" -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("Done: $Out\SabljaPlayer\SabljaPlayer.exe ({0:N0} MB)" -f $mb) -ForegroundColor Green
