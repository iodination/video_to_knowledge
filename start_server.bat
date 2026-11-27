@echo off
REM ====================================================================
REM Douyin Audio Distill Assistant - Windows Startup Script
REM Conda root: D:\miniconda
REM Conda env:  audio2text (pre-configured)
REM ====================================================================

set "CONDA_ROOT=D:\miniconda"
set "CONDA_ENV=audio2text"
cd /d "%~dp0"

echo ================================================================
echo  Douyin Audio Distill Assistant - Starting...
echo ================================================================

REM Activate conda env via absolute path (no PATH dependency)
if not exist "%CONDA_ROOT%\Scripts\activate.bat" (
    echo [ERROR] Conda activate script not found: %CONDA_ROOT%\Scripts\activate.bat
    echo         Please check CONDA_ROOT in this script.
    pause
    exit /b 1
)

call "%CONDA_ROOT%\Scripts\activate.bat" %CONDA_ENV%
if errorlevel 1 (
    echo [ERROR] Failed to activate conda env: %CONDA_ENV%
    echo         Please verify the env exists: conda env list
    pause
    exit /b 1
)

echo [INFO] Active env: %CONDA_ENV% (%CONDA_PREFIX%)

REM Install deps if missing
python -c "import flask, dotenv" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing Python dependencies...
    pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Dependency install failed. Run manually: pip install -r requirements.txt
        pause
        exit /b 1
    )
)

echo [INFO] Starting Flask server...
echo [INFO] Browser will open: http://127.0.0.1:5000
echo [INFO] Press Ctrl+C to stop.
echo ================================================================

python app.py

pause
