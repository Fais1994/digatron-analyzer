@echo off
REM Run from source (needs Python + requirements installed once).
cd /d "%~dp0"
python -m digatron_analyzer %*
