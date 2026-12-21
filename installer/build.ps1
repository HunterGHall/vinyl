# Builds dist\vinyl-setup.exe: the app packaged with PyInstaller, wrapped in the Inno Setup installer.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$version = (Select-String -Path vinyl\__init__.py -Pattern '^VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1).Matches[0].Groups[1].Value
Write-Host "Building Vinyl $version"

# one folder rather than one file: it starts faster and antivirus tools mind it less
python -m PyInstaller --noconfirm --clean --noconsole --name vinyl `
  --icon "$root\installer\vinyl.ico" `
  --add-data "$root\static;static" `
  --add-data "$root\vinyl\music\aisync_worker.py;vinyl/music" `
  --add-data "$root\vinyl\music\beat_worker.py;vinyl/music" `
  --add-data "$root\installer\vinyl.ico;." `
  --collect-submodules winrt `
  --exclude-module tkinter --exclude-module cryptography --exclude-module gevent --exclude-module PIL `
  --distpath dist --workpath build --specpath build `
  run.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }

$iscc = @(
  (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source,
  "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
  "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
  "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 not found. Install it with: winget install JRSoftware.InnoSetup' }

& $iscc "/DAppVersion=$version" installer\vinyl.iss
if ($LASTEXITCODE -ne 0) { throw 'ISCC failed' }
Write-Host "Done: $root\dist\vinyl-setup.exe"
