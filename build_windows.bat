@echo off
rem Builds the Windows app into dist\windows\Lifer.exe (one file, nothing else to install).
rem Needs Python 3.10+ from python.org (tick "Add python.exe to PATH" when installing it).
cd /d "%~dp0"
if not exist .venv-win (
  py -3 -m venv .venv-win || python -m venv .venv-win || goto :nopython
)
.venv-win\Scripts\python -m pip install -q -r requirements-dev.txt || goto :fail
for /f "tokens=2 delims==" %%v in ('findstr /b "version" pyproject.toml') do set VERSION=%%~v
set VERSION=%VERSION: =%
set VERSION=%VERSION:"=%
.venv-win\Scripts\flet pack src\main.py --name Lifer --icon "%CD%\packaging\windows\Lifer.ico" ^
  --add-data "%CD%\src\assets;assets" --add-data "%CD%\src\lifer\business\fonts;lifer\business\fonts" ^
  --distpath dist\windows ^
  --product-name Lifer --product-version "%VERSION%" --file-description "Lifer - life planner" -y ^
  -- --workpath build\pack-win --specpath build\pack-win || goto :fail
copy /y packaging\windows\HOW-TO-INSTALL.txt dist\windows\ >nul
echo.
echo Built dist\windows\Lifer.exe %VERSION%. Double-click it to start Lifer.
goto :eof

:nopython
echo Python was not found. Install it from https://www.python.org/downloads/ and run this again.
exit /b 1

:fail
echo The build failed (see the messages above).
exit /b 1
