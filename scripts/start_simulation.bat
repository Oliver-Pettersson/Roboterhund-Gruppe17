@echo off
setlocal

cd /d "%~dp0\.."

REM Ensure pixi from standard user install is in PATH
if exist "%USERPROFILE%\.pixi\bin" (
    set "PATH=%USERPROFILE%\.pixi\bin;%PATH%"
)

REM Check for Pixi
where pixi >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Pixi could not be found. Please install Pixi first:
    echo powershell -ExecutionPolicy Bypass -c "irm -useb https://pixi.sh/install.ps1 | iex"
    pause
    exit /b 1
)

REM Detect WEBOTS_HOME if not already explicitly set
if not defined WEBOTS_HOME (
    if exist "%LOCALAPPDATA%\Programs\Webots" (
        set "WEBOTS_HOME=%LOCALAPPDATA%\Programs\Webots"
    ) else if exist "%ProgramFiles%\Webots" (
        set "WEBOTS_HOME=%ProgramFiles%\Webots"
    )
)
if not defined WEBOTS_HOME (
    echo [ERROR] Webots could not be found. Please install Webots R2025a or set WEBOTS_HOME.
    pause
    exit /b 1
)
if not exist "%WEBOTS_HOME%" (
    echo [ERROR] WEBOTS_HOME directory does not exist: "%WEBOTS_HOME%"
    pause
    exit /b 1
)

REM Warn if local perception models are missing (non-blocking)
if not exist "models\voice\vosk-model-small-de-0.15" (
    echo [WARN] Vosk voice model not found at models\voice\vosk-model-small-de-0.15.
    echo        See models\voice\README.md or run with voice:=false.
)
if not exist "models\gesture\hand_landmarker.task" (
    echo [WARN] MediaPipe hand model not found at models\gesture\hand_landmarker.task.
    echo        See models\gesture\README.md or run with gesture:=false.
)

REM Check for Visual Studio C++ Build Tools (required by colcon/CMake for pren_interfaces)
call pixi run cmd /c "if not defined VisualStudioVersion exit /b 1"
if errorlevel 1 (
    echo [ERROR] Visual Studio C++ Build Tools were not detected ^(VisualStudioVersion is not set^).
    echo         Building ROS 2 interfaces ^(pren_interfaces^) on Windows requires MSVC Build Tools.
    echo.
    echo         Install Visual Studio 2022 Build Tools ^(C++ workload^) by running in PowerShell:
    echo         winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
    echo.
    echo         After installation completes, re-run this script.
    pause
    exit /b 1
)

echo [INFO] Building ROS 2 workspace...
call pixi run build
if errorlevel 1 (
    echo [ERROR] colcon build failed.
    pause
    exit /b 1
)

echo =========================================================================
echo  Starting PREN Integrated Simulation Pipeline (Gruppe 17)
echo  Webots + Bridge + dog_behavior + Bedienfenster + Sprache + Gesten (ROS 2)
echo =========================================================================
pixi run cmd /c "cd workspace && call .\install\local_setup.bat && ros2 launch pren_bringup simulation.launch.py %*"

if errorlevel 1 (
    echo [ERROR] Simulation exited with an error.
    pause
)
