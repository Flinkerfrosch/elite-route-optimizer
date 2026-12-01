@echo off
rem Exobiologie-Statistik per Doppelklick (Standard: letzte 7 Tage).
rem Anderer Zeitraum z.B.: stats.bat --days 30
cd /d "%~dp0"
python stats.py %*
echo.
pause
