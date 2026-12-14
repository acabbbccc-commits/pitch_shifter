$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONPATH = "$PSScriptRoot\.deps"
$ffmpeg = (Get-Command ffmpeg.exe).Source
python -m PyInstaller --noconfirm --windowed --onedir --name ToneCut --icon tone.ico --add-binary "$ffmpeg;." --exclude-module tkinter --exclude-module scipy --exclude-module matplotlib --exclude-module torch --log-level WARN main.py
if ($LASTEXITCODE) { throw 'Build failed' }
