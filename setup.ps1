# Installs the clawd host tool into %USERPROFILE%\.clawd-cyd (does not touch Claude settings).
$ErrorActionPreference = 'Stop'
$base = Join-Path $HOME '.clawd-cyd'
$venv = Join-Path $base 'venv'
$py = Join-Path $venv 'Scripts\python.exe'

function Test-Python($exe) {
    try { & $exe -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>$null | Out-Null; return $LASTEXITCODE -eq 0 } catch { return $false }
}

if (-not (Test-Path $py)) {
    $found = @('python', 'py', 'python3', "$HOME\.platformio\python3\python.exe") | Where-Object { Test-Python $_ } | Select-Object -First 1
    if (-not $found) { throw 'Python 3.10 or newer is needed: https://www.python.org/downloads/' }
    & $found -m venv $venv
    if ($LASTEXITCODE) { throw 'Could not create the Python environment' }
}
$clawd = Join-Path $venv 'Scripts\clawd.exe'
if (Test-Path $clawd) { & $clawd stop | Out-Null; Start-Sleep 1 }
& $py -m pip install --quiet --disable-pip-version-check (Join-Path $PSScriptRoot 'host')
if ($LASTEXITCODE) { throw 'pip install failed' }
& $py -m pip install --quiet --disable-pip-version-check --force-reinstall --no-deps (Join-Path $PSScriptRoot 'host')
if ($LASTEXITCODE) { throw 'pip install failed' }
Set-Content -Encoding ascii (Join-Path $PSScriptRoot 'clawd.cmd') '@"%USERPROFILE%\.clawd-cyd\venv\Scripts\clawd.exe" %*'
Write-Host 'Done. Next: .\clawd install'
