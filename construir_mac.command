#!/bin/bash
# Genera "Extractor EEFF.app" en la carpeta dist (doble clic en Finder).
cd "$(dirname "$0")" || exit 1
PY=$(command -v python3.12 || command -v python3)
if [ -z "$PY" ]; then
  echo "No se encontró Python 3. Instálalo desde https://www.python.org/downloads/ y vuelve a intentar."
  read -r -p "Pulsa Enter para cerrar"; exit 1
fi
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements-dev.txt || { echo "Falló la instalación de bibliotecas."; read -r; exit 1; }
.venv/bin/pyinstaller --noconfirm --clean --workpath build ExtractorEEFF.spec || { echo "Falló el empaquetado."; read -r; exit 1; }
rm -rf "dist/Extractor EEFF" build
echo
echo "Listo: dist/Extractor EEFF.app"
open dist
