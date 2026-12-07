$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $RepoRoot

if (Test-Path "$HOME\.pixi\bin") {
    $env:PATH = "$HOME\.pixi\bin;$env:PATH"
}

if (-not (Get-Command pixi -ErrorAction SilentlyContinue)) {
    Write-Error "Pixi could not be found. Please install Pixi first: powershell -ExecutionPolicy Bypass -c `"irm -useb https://pixi.sh/install.ps1 | iex`""
    exit 1
}

if (-not $env:WEBOTS_HOME) {
    if (Test-Path "$env:LOCALAPPDATA\Programs\Webots") {
        $env:WEBOTS_HOME = "$env:LOCALAPPDATA\Programs\Webots"
    } elseif (Test-Path "$env:ProgramFiles\Webots") {
        $env:WEBOTS_HOME = "$env:ProgramFiles\Webots"
    }
}
if (-not $env:WEBOTS_HOME -or -not (Test-Path $env:WEBOTS_HOME)) {
    Write-Host "[ERROR] Webots could not be found. Please install Webots R2025a or set WEBOTS_HOME." -ForegroundColor Red
    exit 1
}

if (-not (Test-Path "$RepoRoot\models\voice\vosk-model-small-de-0.15")) {
    Write-Warning "Vosk voice model not found at models\voice\vosk-model-small-de-0.15. See models\voice\README.md or run with voice:=false."
}
if (-not (Test-Path "$RepoRoot\models\gesture\hand_landmarker.task")) {
    Write-Warning "MediaPipe hand model not found at models\gesture\hand_landmarker.task. See models\gesture\README.md or run with gesture:=false."
}

pixi run --manifest-path "$RepoRoot\pixi.toml" cmd /c "if not defined VisualStudioVersion exit /b 1"
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Visual Studio C++ Build Tools were not detected (VisualStudioVersion is not set)." -ForegroundColor Red
    Write-Host "        Building ROS 2 interfaces (pren_interfaces) on Windows requires MSVC Build Tools." -ForegroundColor Red
    Write-Host ""
    Write-Host "        Install Visual Studio 2022 Build Tools (C++ workload) by running in PowerShell:" -ForegroundColor Yellow
    Write-Host '        winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"' -ForegroundColor White
    Write-Host ""
    Write-Host "        After installation completes, re-run this script." -ForegroundColor Yellow
    exit 1
}

Write-Host "[INFO] Building ROS 2 workspace..." -ForegroundColor Cyan
pixi run --manifest-path "$RepoRoot\pixi.toml" build
if ($LASTEXITCODE -ne 0) {
    Write-Error "colcon build failed."
    exit 1
}

Write-Host "=========================================================================" -ForegroundColor Green
Write-Host " Starting PREN Integrated Simulation Pipeline (Gruppe 17)" -ForegroundColor Green
Write-Host " Webots + Bridge + dog_behavior + Bedienfenster + Sprache + Gesten (ROS 2)" -ForegroundColor Green
Write-Host "=========================================================================" -ForegroundColor Green

$LaunchArgs = ($args -join " ")
pixi run --manifest-path "$RepoRoot\pixi.toml" powershell -NoExit -Command "cd workspace; . .\install\local_setup.ps1; ros2 launch pren_bringup simulation.launch.py $LaunchArgs"
