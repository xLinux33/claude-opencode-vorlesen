@echo off
rem vorlesen und Diktat unter Windows einrichten (Piper-Stimmen, Ton ueber winsound).
cd /d "%~dp0"
py -3 installieren.py %* || python installieren.py %*
pause
