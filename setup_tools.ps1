$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BinDir = Join-Path $Root "bin"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

Write-Host "Downloading NKit CLI..."
$nkitZip = Join-Path $BinDir "nkit_cli.zip"
Invoke-WebRequest -Uri "https://github.com/Nanook/NKit/releases/download/v3.2.2/NKit_win-x64_CLI_3.2.2.zip" -OutFile $nkitZip
Expand-Archive -Path $nkitZip -DestinationPath (Join-Path $BinDir "nkit") -Force
Remove-Item $nkitZip -Force

Write-Host "Downloading nodtool..."
Invoke-WebRequest -Uri "https://github.com/encounter/nod/releases/download/v2.0.0-alpha.12/nodtool-windows-x86_64.exe" -OutFile (Join-Path $BinDir "nodtool.exe")

Write-Host "Downloading Wiimms ISO Tools (wit)..."
$witZip = Join-Path $BinDir "wit.zip"
$witTmp = Join-Path $BinDir "wit_tmp"
Invoke-WebRequest -Uri "https://wit.wiimm.de/download/wit-v3.05a-r8638-cygwin64.zip" -OutFile $witZip
Expand-Archive -Path $witZip -DestinationPath $witTmp -Force
$sub = Get-ChildItem $witTmp | Select-Object -First 1
$witDest = Join-Path $BinDir "wit"
if (Test-Path $witDest) { Remove-Item $witDest -Recurse -Force }
Move-Item -Path $sub.FullName -Destination $witDest -Force
Remove-Item $witTmp, $witZip -Recurse -Force

Write-Host "All conversion tools installed in $BinDir"
