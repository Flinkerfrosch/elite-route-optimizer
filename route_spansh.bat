@echo off
rem Elite Exobiologie-Route per Doppelklick, Bodies online bei Spansh suchen (ohne CSV).
rem Liest die aktuelle Position aus den Elite-Journal-Dateien und nimmt die
rem eingebauten Filter (High metal content, duenne Atmosphaere, max. 0,27 g).
cd /d "%~dp0"
python optimizer.py --spansh %*
echo.
pause
