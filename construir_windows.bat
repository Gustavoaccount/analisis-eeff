@echo off
rem Genera "Extractor EEFF.exe" en la carpeta dist (doble clic en el Explorador de Windows).
chcp 65001 >nul
cd /d "%~dp0"

set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
  echo No se encontro Python.
  echo Instalalo desde https://www.python.org/downloads/ marcando "Add python.exe to PATH" y vuelve a ejecutar este archivo.
  pause
  exit /b 1
)

if not exist ".venv-win" %PY% -m venv .venv-win
if errorlevel 1 goto error
call ".venv-win\Scripts\activate.bat"
python -m pip install --quiet --upgrade pip
pip install --quiet -r requirements-dev.txt
if errorlevel 1 goto error
pyinstaller --noconfirm --clean --workpath build ExtractorEEFF.spec
if errorlevel 1 goto error
rmdir /s /q build 2>nul

echo.
echo Listo: dist\Extractor EEFF.exe
explorer dist
pause
exit /b 0

:error
echo.
echo Algo fallo. Copia el mensaje de arriba para revisarlo.
pause
exit /b 1
