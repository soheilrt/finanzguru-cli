# Install finanzguru on Windows.
#
# By default this downloads the prebuilt release asset. If that asset is not
# available (or -FromSource is passed), it transparently downloads the source
# archive and builds the single-file binary locally with PyInstaller.
#
# Usage (PowerShell):
#   irm https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.ps1 | iex
#
# With options:
#   irm https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.ps1 -OutFile install.ps1
#   .\install.ps1 -Version v0.3.0 -InstallDir "$env:LOCALAPPDATA\Programs\finanzguru"
#   .\install.ps1 -FromSource
#
# Environment overrides:
#   FINANZGURU_VERSION, FINANZGURU_INSTALL_DIR, FINANZGURU_REPO
[CmdletBinding()]
param(
    [string]$Version = $(if ($env:FINANZGURU_VERSION) { $env:FINANZGURU_VERSION } else { "latest" }),
    [string]$InstallDir = $(if ($env:FINANZGURU_INSTALL_DIR) { $env:FINANZGURU_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA "Programs\finanzguru" }),
    [string]$Repo = $(if ($env:FINANZGURU_REPO) { $env:FINANZGURU_REPO } else { "soheilrt/finanzguru-cli" }),
    [switch]$FromSource,
    [switch]$NoFallback,
    [switch]$NoPathUpdate
)

$ErrorActionPreference = "Stop"
$Asset = "finanzguru-windows-x86_64.exe"

if ($Version -eq "latest") {
    $PrebuiltUrl = "https://github.com/$Repo/releases/latest/download/$Asset"
    $SourceUrl = "https://github.com/$Repo/archive/refs/heads/main.zip"
} else {
    $Tag = if ($Version.StartsWith("v")) { $Version } else { "v$Version" }
    $PrebuiltUrl = "https://github.com/$Repo/releases/download/$Tag/$Asset"
    $SourceUrl = "https://github.com/$Repo/archive/refs/tags/$Tag.zip"
}

function Add-ToUserPath {
    param([string]$Dir)
    if ($NoPathUpdate) { return }
    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $Parts = if ($UserPath) {
        @($UserPath.Split(";") | Where-Object { $_ })
    } else { @() }
    if ($Parts -notcontains $Dir) {
        $NewPath = if ($UserPath) { "$UserPath;$Dir" } else { $Dir }
        [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
        if (-not (($env:Path -split ';') -contains $Dir)) {
            $env:Path = "$env:Path;$Dir"
        }
        Write-Host "Added $Dir to the user PATH (new terminals will pick it up)."
    }
}

function Invoke-SourceBuild {
    param([string]$WorkDir)
    Write-Host "Building finanzguru locally from source ($Version)..."

    $Candidates = @()
    foreach ($Name in @("python", "python3")) {
        $Command = Get-Command $Name -ErrorAction SilentlyContinue
        if ($Command) { $Candidates += ,@($Command.Source) }
    }
    $PyLauncher = Get-Command "py" -ErrorAction SilentlyContinue
    if ($PyLauncher) { $Candidates += ,@($PyLauncher.Source, "-3") }

    $Python = $null
    foreach ($Candidate in $Candidates) {
        $Prefix = @($Candidate | Select-Object -Skip 1)
        & $Candidate[0] @Prefix -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $Python = $Candidate; break }
    }
    if ($null -eq $Python) {
        throw "building from source requires Python >= 3.10 (python/python3/py not found)"
    }

    $Archive = Join-Path $WorkDir "source.zip"
    $ExtractDir = Join-Path $WorkDir "src"
    Write-Host "Downloading source archive..."
    Invoke-WebRequest -Uri $SourceUrl -OutFile $Archive -UseBasicParsing
    Expand-Archive -Path $Archive -DestinationPath $ExtractDir -Force
    $SrcDir = Get-ChildItem -Path $ExtractDir -Directory | Select-Object -First 1
    if ($null -eq $SrcDir) { throw "source archive was empty" }
    $Script = Join-Path $SrcDir.FullName "scripts\install_source.py"
    if (-not (Test-Path $Script)) {
        throw "downloaded source archive does not contain scripts\install_source.py"
    }

    $Prefix = @($Python | Select-Object -Skip 1)
    $ScriptArgs = @($Script, "--install-dir", $InstallDir)
    & $Python[0] @Prefix @ScriptArgs
    if ($LASTEXITCODE -ne 0) {
        throw "local source build failed with exit code $LASTEXITCODE"
    }
}

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$Target = Join-Path $InstallDir "finanzguru.exe"
$WorkDir = Join-Path ([System.IO.Path]::GetTempPath()) ("finanzguru-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null

try {
    $Installed = $false
    if (-not $FromSource) {
        Write-Host "Downloading prebuilt $Asset ($Version)..."
        $TempExe = Join-Path $WorkDir "finanzguru.exe"
        try {
            Invoke-WebRequest -Uri $PrebuiltUrl -OutFile $TempExe -UseBasicParsing
            if ((Get-Item $TempExe).Length -gt 0) {
                Copy-Item -Force $TempExe $Target
                $Installed = $true
            } else {
                Write-Host "Downloaded prebuilt binary is empty."
            }
        } catch {
            Write-Host "Prebuilt binary is not available for this platform/version."
        }
    }

    if (-not $Installed) {
        if ($FromSource -or -not $NoFallback) {
            if (-not $FromSource) { Write-Host "Falling back to a local build from source..." }
            Invoke-SourceBuild -WorkDir $WorkDir
            $Installed = $true
        } else {
            throw "no prebuilt binary available and -NoFallback was specified"
        }
    }

    if (-not $Installed -or -not (Test-Path $Target)) {
        throw "installation failed"
    }
    Add-ToUserPath -Dir $InstallDir
    & $Target --version
    Write-Host "Installed $Target"
    Write-Host "Run: finanzguru --help"
} finally {
    Remove-Item -Recurse -Force $WorkDir -ErrorAction SilentlyContinue
}
