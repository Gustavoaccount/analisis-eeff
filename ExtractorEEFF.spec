# Receta de PyInstaller: genera "Extractor EEFF.app" en Mac y "Extractor EEFF.exe" en Windows.
import sys
from PyInstaller.utils.hooks import collect_data_files

sys.path.insert(0, SPECPATH)
from extractor import __version__

NOMBRE = "Extractor EEFF"
a = Analysis(
    ["main.py"],
    datas=collect_data_files("certifi"),
    excludes=["tkinter", "unittest", "pydoc", "pymupdf4llm", "pymupdf_layout", "numpy", "pandas",
              "matplotlib", "PIL", "pytest", "_pytest", "ruff", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.QtPdf", "PySide6.QtSvg", "PySide6.QtOpenGL"],
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NOMBRE, console=False,
              icon="assets/icono.png")
    coll = COLLECT(exe, a.binaries, a.datas, name=NOMBRE)
    app = BUNDLE(coll, name=NOMBRE + ".app", icon="assets/icono.png",
                 bundle_identifier="local.extractor.eeff",
                 info_plist={"NSHighResolutionCapable": True, "CFBundleShortVersionString": __version__,
                             "CFBundleDisplayName": NOMBRE, "LSMinimumSystemVersion": "11.0"})
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=NOMBRE, console=False,
              icon="assets/icono.png")
