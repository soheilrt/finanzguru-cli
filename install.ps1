# Install a prebuilt finanzguru.exe on Windows from GitHub releases.
#
# Usage (PowerShell):
#   irm https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.ps1 | iex
#
# With options:
#   irm https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.ps1 -OutFile install.ps1
#   .\install.ps1 -Version v0.3.0 -InstallDir "$env:LOCALAPPDATA\Programs\finanzguru"
#
# Environment overrides:
#   FINANZGURU_VERSION, FINANZGURU_INSTALL_DIR, FINANZGURU_REPO
[CmdletBinding()]
param(
    [string]$Version = $(if ($env:FINANZGURU_VERSION) { $env:FINANZGURU_VERSION } else { "latest" }),
    [string]$InstallDir = $(if ($env:FINANZGURU_INSTALL_DIR) { $env:FINANZGURU_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA "Programs\finanzguru" }),
    [string]$Repo = $(if ($env:FINANZGURU_REPO) { $env:FINANZGURU_REPO } else { "soheilrt/finanzguru-cli" }),
    [switch]$NoPathUpdate
)

$ErrorActionPreference = "Stop"
$Asset = "finanzguru-windows-x86_64.exe"

if ($Version -eq "latest") {
    $Url = "https://github.com/$Repo/releases/latest/download/$Asset"
} else {
    $Tag = if ($Version.StartsWith("v")) { $Version } else { "v$Version" }
    $Url = "https://github.com/$Repo/releases/download/$Tag/$Asset"
}

Write-Host "Downloading $Asset ($Version)..."
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$Target = Join-Path $InstallDir "finanzguru.exe"
Invoke-WebRequest -Uri $Url -OutFile $Target -UseBasicParsing

if (-not $NoPathUpdate) {
    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $Parts = if ($UserPath) { $UserPath.Split(";", [System.StringSplitOptions]::RemoveEmptyEntries) } else { @() }
    if ($Parts -notcontains $InstallDir) {
        $NewPath = if ($UserPath) { "$UserPath;$InstallDir" } else { $InstallDir }
        [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
        if (-not ($env:Path.Split(";") -contains $InstallDir)) {
            $env:Path = "$env:Path;$InstallDir"
        }
        Write-Host "Added $InstallDir to the user PATH (new terminals will pick it up)."
    }
}

& $Target --version
Write-Host "Installed $Target"
Write-Host "Run: finanzguru --help"
