$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONPATH = "$PSScriptRoot\.deps"
python -m PyInstaller --noconfirm --distpath release\synced --workpath build_split --log-level WARN ToneCut.spec
if ($LASTEXITCODE) { throw 'Build failed' }
