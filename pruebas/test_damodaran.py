import datetime as dt
import io
import json

import pytest
from openpyxl import Workbook

from extractor import config, damodaran, mercado, red


class HojaFalsa:
    """Lo que se usa de una hoja de xlrd (que solo lee: no puede crear archivos .xls de prueba)."""

    def __init__(self, filas):
        self.filas, self.nrows = filas, len(filas)

    def row_values(self, i):
        return self.filas[i]


def poner_tabla(monkeypatch, filas):
    libro = type("Libro", (), {"datemode": 0, "sheets": lambda _: [HojaFalsa([["Notas", ""]]), HojaFalsa(filas)]})()
    monkeypatch.setattr(damodaran.xlrd, "open_workbook", lambda **_: libro)


def test_leer_tabla_con_titulos_de_otros_anios(monkeypatch):
    poner_tabla(monkeypatch, [
        ["Date updated:", 46027.0, ""],
        ["Industry  Name", "Number of firms", "Beta ", "Tax rate", "Unlevered beta corrected for cash"],
        ["Semiconductor ", 66.0, 1.52, 0.05, 1.5],
        ["Publshing & Newspapers", 20.0, 1.0, "NA", 0.8],
        ["", "", "", "", ""]])
    t = damodaran._leer_tabla(b"")
    assert (t.anio, t.actualizada) == (2025, dt.date(2026, 1, 5))
    assert list(t.industrias) == ["Semiconductor", "Publishing & Newspapers"]
    assert t.industrias["Semiconductor"]["Effective Tax rate"] == 0.05
    assert t.industrias["Publishing & Newspapers"]["Effective Tax rate"] is None
    assert t.beta("Semiconductor") == 1.5 and t.beta("Otra") is None


def test_avisa_si_la_tabla_cambia_de_formato(monkeypatch):
    poner_tabla(monkeypatch, [["Otra cosa", "x"]])
    with pytest.raises(RuntimeError, match="formato"):
        damodaran._leer_tabla(b"")


def test_si_la_tabla_del_anio_no_esta_publicada_se_usa_la_anterior(monkeypatch):
    """A comienzos de enero la página aún tiene la del año previo."""
    def obtener(url, *_):
        if url.endswith("betas26.xls"):
            raise LookupError("no existe")
        return b"2025"
    monkeypatch.setattr(red, "obtener", obtener)
    monkeypatch.setattr(damodaran, "_leer_tabla", lambda c: damodaran.Tabla(int(c), dt.date(2026, 1, 5), {}))
    monkeypatch.setattr(damodaran, "_tablas", {})
    assert damodaran.tabla_para(dt.date(2026, 12, 31)).anio == 2025
    with pytest.raises(LookupError):
        damodaran.tabla_para(dt.date(2010, 12, 31))


def test_ultimo_anio_cerrado():
    assert mercado.ultimo_anio_cerrado(dt.date(2025, 9, 27)) == 2024
    assert mercado.ultimo_anio_cerrado(dt.date(2025, 12, 27)) == 2025
    assert mercado.ultimo_anio_cerrado(dt.date(2026, 1, 31)) == 2025


@pytest.fixture
def lista(monkeypatch, tmp_path):
    """Lista de empresas simulada.  Devuelve las descargas hechas y la carpeta de la copia local."""
    wb = Workbook()
    for f in (["Company Name", "Exchange:Ticker", "Industry Group", "Primary Sector", "SIC Code", "Country"],
              ["Cresco Labs Inc. (CNSX:CL)", "CNSX:CL", "Drugs (Pharmaceutical)", "", "", "United States"],
              ["Otra (TSE:KO)", "TSE:KO", "Machinery", "", "", "Japan"],
              ["Colgate-Palmolive Company (NYSE:CL)", "NYSE:CL", "Household Products", "", "", "United States"],
              ["Berkshire Hathaway Inc. (NYSE:BRK.A)", "NYSE:BRK.A", "Diversified", "", "", "United States"],
              ["Alphabet Inc. (NasdaqGS:GOOGL)", "NasdaqGS:GOOGL", "Software (Entertainment)", "", "", "United States"],
              ["Accenture plc (NYSE:ACN)", "NYSE:ACN", "Information Services", "", "", "Ireland"]):
        wb.active.append(f)
    archivo, descargas = io.BytesIO(), []
    wb.save(archivo)
    monkeypatch.setattr(red, "obtener", lambda url, *_: descargas.append(url) or archivo.getvalue())
    monkeypatch.setattr(config, "carpeta_temporal", lambda: str(tmp_path / "copia"))
    return descargas, tmp_path / "copia" / "industrias_damodaran.json"


def test_industria(lista):
    assert damodaran.industria("CL")[0] == "Household Products"               # y no la de la bolsa canadiense
    assert damodaran.industria("BRK-B")[0] == "Diversified"                   # otra clase de acciones
    assert damodaran.industria("GOOG", "ALPHABET INC.")[0] == "Software (Entertainment)"
    assert damodaran.industria("ACN")[0] == "Information Services"            # extranjera que cotiza en EE. UU.
    assert damodaran.industria("KO", "OTRA") == ("", "")
    assert len(lista[0]) == 1                                                 # después usa la copia local


def test_la_copia_local_se_renueva_y_sirve_sin_conexion(lista, monkeypatch):
    descargas, copia = lista
    damodaran.industria("CL")
    datos = json.loads(copia.read_text(encoding="utf-8"))
    copia.write_text(json.dumps(datos | {"fecha": "2020-01-01"}), encoding="utf-8")
    damodaran.industria("CL")
    assert len(descargas) == 2

    def falla(*_):
        raise RuntimeError("sin conexión")
    copia.write_text(json.dumps(datos | {"fecha": "2020-01-01"}), encoding="utf-8")
    monkeypatch.setattr(red, "obtener", falla)
    assert damodaran.industria("CL")[0] == "Household Products"
    copia.write_text("dañado", encoding="utf-8")
    with pytest.raises(RuntimeError):
        damodaran.industria("CL")
