@echo off
rem Builds dist\IgorPlugins-Setup.exe (needs Python + PyInstaller + Pillow). Run from the repo root.
if exist build\payload rmdir /s /q build\payload
robocopy IgorSurface build\payload\fusion\IgorSurface /E /XD __pycache__ >nul
robocopy IgorPattern build\payload\fusion\IgorPattern /E /XD __pycache__ >nul
robocopy SolidCraft build\payload\solidcraft *.zip >nul
python -m PyInstaller --noconfirm --onefile --windowed --name IgorPlugins-Setup ^
  --specpath build --icon "%CD%\IgorSurface\resources\quadPatch\32x32@2x.png" ^
  --add-data "%CD%\build\payload\fusion;fusion" --add-data "%CD%\build\payload\solidcraft;solidcraft" ^
  --distpath dist --workpath build installer\installer.py
