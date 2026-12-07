@echo off
rem Oberflaeche (Route, Proben, Statistik) per Doppelklick starten.
rem Startet ohne Konsolenfenster (pythonw). Falls pythonw fehlt, mit Konsole.
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw gui.py %*
) else (
    python gui.py %*
    if errorlevel 1 pause
)
