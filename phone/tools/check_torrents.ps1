# Try the phone's torrent engine on this PC, against a second torrent session here: .\phone\tools\check_torrents.ps1
# Everything it needs (about 40 MB) is put in a temp folder and removed again.
$ErrorActionPreference = "Stop"
$phone = Split-Path $PSScriptRoot
$ver = (Select-String -Path "$phone\android\app\build.gradle.kts" -Pattern 'libtorrent4j:libtorrent4j:([\d.-]+)').Matches[0].Groups[1].Value
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("sablja-torrents-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $tmp | Out-Null
try {
    $repo = "https://repo1.maven.org/maven2/org/libtorrent4j"
    Invoke-WebRequest "$repo/libtorrent4j/$ver/libtorrent4j-$ver.jar" -OutFile "$tmp\lt.jar" -TimeoutSec 60
    Invoke-WebRequest "$repo/libtorrent4j-windows/$ver/libtorrent4j-windows-$ver.jar" -OutFile "$tmp\win.zip" -TimeoutSec 60
    Expand-Archive "$tmp\win.zip" "$tmp\win"
    javac -nowarn -d "$tmp\classes" -cp "$tmp\lt.jar" "$phone\android\app\src\main\java\com\sablja\player\Torrents.java" "$PSScriptRoot\TorrentCheck.java"
    if ($LASTEXITCODE -ne 0) { throw "It does not compile" }
    java "-Dlibtorrent4j.jni.path=$tmp\win\lib\x86_64\libtorrent4j.dll" -cp "$tmp\classes;$tmp\lt.jar" com.sablja.player.TorrentCheck "$tmp\run"
    if ($LASTEXITCODE -ne 0) { throw "The torrent check failed" }
} finally {
    Remove-Item -Recurse -Force $tmp
}
