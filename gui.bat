@echo off
rem Oberflaeche per Doppelklick starten (ohne Konsolenfenster).
rem Sucht pythonw, dann den Python-Launcher pyw; sonst mit Konsole bzw. Hinweis.
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw gui.py %*
    exit /b
)
where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 gui.py %*
    exit /b
)
where python >nul 2>nul
if %errorlevel%==0 (
    python gui.py %*
    if errorlevel 1 pause
    exit /b
)
echo Python wurde nicht gefunden.
echo.
echo Bitte Python 3 von https://www.python.org/downloads/ installieren und im
echo Installer "Add python.exe to PATH" anhaken. Danach gui.bat erneut starten.
echo.
pause
