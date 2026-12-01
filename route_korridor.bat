@echo off
rem Korridor-Route: Kandidaten ENTLANG der Linie aktuelle Position -> Ziel.
rem Standardziel Sagittarius A*. Anderes Ziel z.B.: route_korridor.bat --ziel Colonia
rem Seitlich begrenzen z.B.: route_korridor.bat --korridor 300
rem Ergebnis landet in route_korridor.csv
cd /d "%~dp0"
python optimizer.py --min-bodies 1 --ziel "Sagittarius A*" --out route_korridor.csv %*
echo.
pause
