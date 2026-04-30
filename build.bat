@echo off
title SQL Skills Tester - Build
echo.
echo  =============================================
echo   SQL Skills Tester - Build Standalone EXE
echo  =============================================
echo.

echo [1/2] Installing dependencies...
py -m pip install flask pyinstaller --quiet
if errorlevel 1 (
    echo ERROR: pip install failed. Make sure Python is installed.
    pause
    exit /b 1
)

echo [2/2] Building executable...
py -m PyInstaller ^
    --onefile ^
    --windowed ^
    --name "SQLSkillsTester" ^
    --add-data "templates;templates" ^
    --add-data "static;static" ^
    --hidden-import flask ^
    --hidden-import jinja2 ^
    --hidden-import werkzeug ^
    app.py

if errorlevel 1 (
    echo.
    echo ERROR: Build failed. See output above.
    pause
    exit /b 1
)

echo.
echo  =============================================
echo   Build complete!
echo   Location: dist\SQLSkillsTester.exe
echo.
echo   To distribute: send SQLSkillsTester.exe
echo   + create a "samples" folder next to it
echo   with your CSV and questions files.
echo  =============================================
echo.
pause
