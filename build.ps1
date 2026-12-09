$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path dist)) { New-Item -ItemType Directory dist | Out-Null }
python -m PyInstaller --onefile --noconsole --name BukengRelay --distpath dist --workpath build --specpath build src/bukeng_relay.py
python -m PyInstaller --onefile --noconsole --name BukengPatcher --add-data 'profiles;profiles' --distpath dist --workpath build --specpath build src/bukeng_patcher.py
Write-Host 'built: dist/BukengRelay.exe dist/BukengPatcher.exe'
