$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$version = python -c "from tandem import __version__; print(__version__)"
python -m PyInstaller --noconfirm --clean --onefile --name tdm --distpath build/engine --workpath build/pyinstaller --collect-all textual packaging/entrypoint.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& .\build\engine\tdm.exe --version
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
npm --prefix desktop run styles
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Push-Location desktop
try {
    npx --no-install electron-builder --win --dir --x64
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
$iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
& $iscc "/DVersion=$version" ".\packaging\tandem.iss"
exit $LASTEXITCODE
