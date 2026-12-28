# Run all tests, in three groups at the same time:   .\tools\test.ps1
Set-Location (Split-Path $PSScriptRoot)
$groups = @(@("tests", "--ignore=tests/test_playback.py"), @("tests/test_playback.py", "-k", "formats"), @("tests/test_playback.py", "-k", "not formats"))
$jobs = $groups | ForEach-Object { Start-ThreadJob -ArgumentList (, $_) { param($a) $o = & .venv\Scripts\python -m pytest -q --tb=short @a 2>&1; [pscustomobject]@{Out = $o; Code = $LASTEXITCODE } } }
$r = $jobs | Wait-Job | Receive-Job
$r | ForEach-Object { $_.Out | Select-Object -Last 40 }
if ($r.Code | Where-Object { $_ }) { exit 1 }
