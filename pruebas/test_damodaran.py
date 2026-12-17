import datetime as dt
import io
import json

import pytest
from betas_ejemplo import archivo, tabla
from openpyxl import Workbook

from extractor import config, damodaran, mercado, red


def test_leer_tabla():
    t = damodaran._leer_tabla(archivo(2025, {"Semiconductor ": 1.5, "Publshing & Newspapers": None},
                                      corregida_con_formula=False))
    assert t.anio == 2025
    assert t.betas == pytest.approx({"Semiconductor": 1.5 / 1.4 / 0.9, "Publishing & Newspapers": 0})
    assert t.nombres == {"Semiconductor": "Semiconductor ", "Publishing & Newspapers": "Publshing & Newspapers"}
    assert (t.hoja, t.cabecera, t.ultima, t.columna) == (1, 3, 5, 7)


def test_avisa_si_la_tabla_cambia_de_formato(monkeypatch):
    monkeypatch.setattr(damodaran, "CORREGIDA", "Otro título")
    with pytest.raises(RuntimeError, match="formato"):
        damodaran._leer_tabla(archivo(2025, {"Semiconductor": 1.5}))


def test_si_la_tabla_del_anio_no_esta_publicada_se_usa_la_anterior(monkeypatch):
    """A comienzos de enero la página aún tiene la del año previo."""
    def obtener(url, *_):
        if url.endswith("betas26.xls"):
            raise LookupError("no existe")
        return b"2025"
    monkeypatch.setattr(red, "obtener", obtener)
    de_2025 = tabla(2025, {})
    monkeypatch.setattr(damodaran, "_leer_tabla", lambda _: de_2025)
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
