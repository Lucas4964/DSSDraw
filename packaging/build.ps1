# Build a self-contained dssdraw folder with PyInstaller (Windows).
# Requires: pip install pyinstaller   (not installed by default)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\dssdraw.spec
Write-Output "Built: dist\dssdraw\dssdraw.exe"
