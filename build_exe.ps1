$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

if (-not (Test-Path $Csc)) {
    throw "Could not find .NET Framework C# compiler at $Csc"
}

& $Csc /nologo /target:winexe /optimize+ `
    /win32icon:"$(Join-Path $Root 'app\icon.ico')" `
    /out:"$(Join-Path $Root 'Wii2WBFS.exe')" `
    "$(Join-Path $Root 'app\launcher.cs')"

Write-Host "Built Wii2WBFS.exe"
