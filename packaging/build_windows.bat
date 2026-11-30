@echo off
REM Build a standalone Windows app in dist\DigatronAnalyzer\ (no Python needed on the target PC).
REM Run from the repository root on a Windows PC that has Python 3.10+ and internet (only for this build step).
python -m venv .venv-build || goto :error
call .venv-build\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller || goto :error
pyinstaller --noconfirm --clean --onefile --windowed --name DigatronAnalyzer --paths . ^
  --exclude-module pyqtgraph.examples ^
  --exclude-module matplotlib --exclude-module tkinter ^
  packaging\launcher.py || goto :error
echo.
echo Done: dist\DigatronAnalyzer.exe  (single file - copy it to the lab PC)
goto :eof
:error
echo Build failed.
exit /b 1
