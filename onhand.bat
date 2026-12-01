@echo off
rem Zeigt per Doppelklick, welche Exobiologie-Proben du gerade dabei hast.
rem (Das Fenster wartet am Ende auf Enter - das macht onhand.py selbst.)
cd /d "%~dp0"
python onhand.py %*
