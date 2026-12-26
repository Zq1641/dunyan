param(
    [string]$Version = "3.0.0",
    [string]$PythonVersion = "3.12.8"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Resolve-Path (Join-Path $ScriptDir "..\..")
$WinProj = Join-Path $ScriptDir "DunyanWin"
$DistDir = Join-Path $ScriptDir "dist"
$ReleaseDir = Join-Path $RepoRoot "release"

Write-Host "=== [1/5] Generate dunyan.ico from app icon PNG ==="
$IconPng = Join-Path $RepoRoot "ui_references\00_遁言APP图标_icon.png"
$IconOut = Join-Path $WinProj "dunyan.ico"
python -c "
import struct, sys
from pathlib import Path
png = Path(r'$IconPng').read_bytes()
header = struct.pack('<HHH', 0, 1, 1)
entry = struct.pack('<BBBBHHII', 0, 0, 0, 0, 1, 32, len(png), 22)
Path(r'$IconOut').write_bytes(header + entry + png)
print('Wrote ICO:', len(header + entry + png), 'bytes')
"

Write-Host "=== [2/5] Build DunyanWin (native WebView2 light shell) ==="
dotnet build (Join-Path $WinProj "DunyanWin.csproj") -c Release -o (Join-Path $ScriptDir "bin_release")

Write-Host "=== [3/5] Assemble dist folder (exe + official Python Embeddable + auditable source) ==="
if (Test-Path $DistDir) { Remove-Item -Recurse -Force $DistDir }
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $DistDir "python") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $DistDir "app") | Out-Null

# Copy compiled native shell & runtime DLLs
Copy-Item -Recurse -Force (Join-Path $ScriptDir "bin_release\*") $DistDir
Copy-Item -Force $IconOut $DistDir

# Download official signed Python Embeddable Package
$PyZipUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
$PyZip = Join-Path $ScriptDir "python-embed.zip"
Write-Host "Downloading official Python Embeddable: $PyZipUrl"
Invoke-WebRequest -Uri $PyZipUrl -OutFile $PyZip
Expand-Archive -Path $PyZip -DestinationPath (Join-Path $DistDir "python") -Force
Remove-Item -Force $PyZip

# Configure python312._pth so app modules resolve cleanly
$PthFile = Get-ChildItem -Path (Join-Path $DistDir "python") -Filter "python*._pth" | Select-Object -First 1
if ($null -ne $PthFile) {
    $PthContent = Get-Content $PthFile.FullName
    $PthContent = $PthContent -replace '^#import site', 'import site'
    $PthContent += "..\app"
    Set-Content -Path $PthFile.FullName -Value $PthContent -Encoding ASCII
}

# Copy plain-text auditable Dunyan core & UI
$AppDist = Join-Path $DistDir "app"
Copy-Item -Recurse -Force (Join-Path $RepoRoot "dunyan_core") (Join-Path $AppDist "dunyan_core")
Copy-Item -Recurse -Force (Join-Path $RepoRoot "dunyan_app") (Join-Path $AppDist "dunyan_app")
Copy-Item -Force (Join-Path $RepoRoot "run_dunyan.py") $AppDist
Copy-Item -Force (Join-Path $RepoRoot "README.md") $AppDist
Copy-Item -Force (Join-Path $RepoRoot "README.zh-CN.md") $AppDist
Copy-Item -Force (Join-Path $RepoRoot "LICENSE") $AppDist

# Strip __pycache__ / *.pyc
Get-ChildItem -Path $AppDist -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem -Path $AppDist -Recurse -File -Filter "*.pyc" | Remove-Item -Force

Write-Host "=== [4/5] Compile Inno Setup Installer ==="
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
$Iscc = Get-Command iscc -ErrorAction SilentlyContinue
if ($null -eq $Iscc) {
    $IsccPath = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    if (-not (Test-Path $IsccPath)) {
        throw "Inno Setup 6 (ISCC.exe) not found. Install it or run via GitHub Actions."
    }
} else {
    $IsccPath = $Iscc.Source
}
& $IsccPath "/DMyAppVersion=$Version" (Join-Path $ScriptDir "dunyan_setup.iss")

Write-Host "=== [5/5] Verify Output ==="
$OutExe = Join-Path $ReleaseDir "Dunyan-v$Version-Windows-Setup.exe"
if (-not (Test-Path $OutExe)) {
    throw "Expected installer not found: $OutExe"
}
Get-Item $OutExe | Select-Object Name, Length
(Get-FileHash -Algorithm SHA256 $OutExe).Hash
