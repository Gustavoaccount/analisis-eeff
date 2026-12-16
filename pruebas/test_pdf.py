import datetime as dt

import pymupdf
import pytest
from ejemplo import crear_pdf

from extractor.pdf_extraccion import extraer_documento
from extractor.verificacion import verificar_documento


@pytest.fixture
def pdf(tmp_path):
    crear_pdf(tmp_path / "acme.pdf")
    return str(tmp_path / "acme.pdf")


def test_leer_un_balance(pdf):
    doc = extraer_documento(pdf)
    assert (doc.empresa, doc.formulario, doc.fin_periodo) == ("ACME CORPORATION", "10-K", dt.date(2025, 12, 31))
    assert doc.error == ""
    est = doc.estado("ESF")
    assert est.escala == 10**6
    assert [p.fin.year for p in est.periodos] == [2025, 2024]
    cifras = {f.etiqueta: f.valores for f in est.filas_datos()}
    assert cifras["Cash and cash equivalents"] == [-1200, 900]
    assert cifras["Other"] == [-50, 0]                       # paréntesis separados de la cifra
    assert cifras["Total assets"] == [1000, 2500]
    assert est.filas_datos()[1].seccion == "Current assets"
    verificar_documento(doc)
    assert {p.resultado for p in doc.pruebas if p.nombre.startswith("Suma de partidas")} == {"ok"}


def test_un_archivo_ilegible_no_interrumpe(tmp_path):
    ruta = tmp_path / "roto.pdf"
    ruta.write_bytes(b"esto no es un PDF")
    assert "No se pudo abrir" in extraer_documento(str(ruta)).error


def test_un_pdf_escaneado_se_explica(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    doc.save(tmp_path / "vacio.pdf")
    assert "escaneado" in extraer_documento(str(tmp_path / "vacio.pdf")).error
