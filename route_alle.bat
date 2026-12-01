@echo off
rem Elite Exobiologie-Route OHNE Mindestanzahl: auch Systeme mit nur 1 Kandidaten-Body.
rem Sucht automatisch den neuesten Spansh-Export (Downloads + dieser Ordner)
rem und liest die aktuelle Position aus den Elite-Journal-Dateien.
rem Ergebnis landet in route_alle.csv (route.bat schreibt weiter route.csv).
cd /d "%~dp0"
python optimizer.py --min-bodies 1 --out route_alle.csv %*
echo.
pause
