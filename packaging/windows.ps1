$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$version = python -c "from tandem import __version__; print(__version__)"
python -m PyInstaller --noconfirm --onefile --name tdm --icon packaging/tandem.png packaging/entrypoint.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
python -m PyInstaller --noconfirm --onefile --windowed --name Tandem --icon packaging/tandem.png packaging/entrypoint.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& .\dist\tdm.exe --version
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
& $iscc "/DVersion=$version" ".\packaging\tandem.iss"
exit $LASTEXITCODE
