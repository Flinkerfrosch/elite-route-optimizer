@echo off
rem Elite Exobiologie-Route per Doppelklick erstellen.
rem Sucht automatisch den neuesten Spansh-Export (Downloads + dieser Ordner)
rem und liest die aktuelle Position aus den Elite-Journal-Dateien.
cd /d "%~dp0"
python optimizer.py %*
echo.
pause
