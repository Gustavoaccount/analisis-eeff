"""Datos inventados que usan todas las pruebas.  Ninguna prueba necesita internet."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")          # sin abrir ventanas en la pantalla

from betas_ejemplo import tabla

from extractor import damodaran, mercado, sec
from extractor.mercado import Dato, Mercado
from extractor.modelos import Documento, EstadoFinanciero, Fila, Periodo


@pytest.fixture(autouse=True)
def sin_internet(monkeypatch):
    """Cualquier intento de conexión hace fallar la prueba."""
    def prohibido(*_args, **_opciones):
        raise AssertionError("una prueba intentó conectarse a internet")
    monkeypatch.setattr(sec, "_pedir", prohibido)
    monkeypatch.setattr("socket.create_connection", prohibido)


def fila(etiqueta, *valores, estandar="", **opciones):
    n = len(valores)
    return Fila(etiqueta, valores=list(valores), estandar=estandar, sec=[""] * n, etiqueta_xbrl=[""] * n,
                es_total=etiqueta.lower().startswith("total"), **opciones)


def documento(ticker="ACME", formulario="10-K", fin=dt.date(2025, 12, 31), meses=12, ventas=100.0, origen="PDF",
              **opciones):
    """Informe coherente: todas sus pruebas internas cuadran."""
    costo, gastos, impuesto = ventas * 0.6, ventas * 0.2, ventas * 0.05
    neta = ventas - costo - gastos - impuesto
    er = EstadoFinanciero("ER", "Statements of Income", escala=10**6, periodos=[Periodo(fin, meses)], filas=[
        fila("Net sales", ventas, estandar="Ingresos totales"),
        fila("Cost of sales", costo, estandar="Costo de ventas"),
        fila("Gross margin", ventas - costo, estandar="Utilidad bruta"),
        fila("Total operating expenses", gastos, estandar="Total gastos operativos"),
        fila("Operating income", ventas - costo - gastos, estandar="Utilidad operativa"),
        fila("Income before taxes", ventas - costo - gastos, estandar="Utilidad antes de impuestos"),
        fila("Provision for income taxes", impuesto, estandar="Impuesto a la renta"),
        fila("Net income", neta, estandar="Utilidad neta")])
    er.filas[3].es_total = False              # el estado no detalla sus partidas
    esf = EstadoFinanciero("ESF", "Balance Sheets", escala=10**6, periodos=[Periodo(fin, 0)], filas=[
        fila("Cash and cash equivalents", 30.0, estandar="Efectivo y equivalentes de efectivo"),
        fila("Inventories", 20.0, estandar="Inventarios"),
        fila("Total assets", 50.0, estandar="Total activo"),
        fila("Accounts payable", 15.0, estandar="Cuentas por pagar comerciales"),
        fila("Common stock", 35.0, estandar="Capital social (acciones comunes)"),
        fila("Total liabilities and equity", 50.0, estandar="Total pasivo y patrimonio")])
    efe = EstadoFinanciero("EFE", "Statements of Cash Flows", escala=10**6, periodos=[Periodo(fin, meses)], filas=[
        fila("Net income", neta, estandar="Utilidad neta"),
        fila("Depreciation", 5.0, estandar="Depreciación y amortización"),
        fila("Net cash provided by operating activities", neta + 5,
             estandar="Flujo de efectivo de actividades de operación"),
        fila("Purchases of property", -4.0, estandar="Inversiones en propiedades, planta y equipo (CapEx)"),
        fila("Other", 1.0),
        fila("Net cash used in investing activities", -3.0, estandar="Flujo de efectivo de actividades de inversión"),
        fila("Dividends paid", -2.0), fila("Repurchases of stock", -1.0),
        fila("Net cash used in financing activities", -3.0,
             estandar="Flujo de efectivo de actividades de financiamiento"),
        fila("Net increase in cash", neta - 1, estandar="Aumento (disminución) neto de efectivo"),
        fila("Cash, beginning of period", 31 - neta, estandar="Efectivo al inicio del período"),
        fila("Cash, end of period", 30.0, estandar="Efectivo al final del período")])
    ruta = opciones.pop("ruta", f"/informes/{ticker}-{fin}.pdf")
    return Documento(ruta=ruta, archivo=os.path.basename(ruta), empresa=f"{ticker} Inc.", ticker=ticker,
                     formulario=formulario, fin_periodo=fin, origen=origen, estados=[er, esf, efe], **opciones)


@pytest.fixture
def anio_completo():
    """Los tres 10-Q (acumulados: 25, 50 y 75) y el 10-K (100) de un año fiscal."""
    cierres = (dt.date(2025, 3, 31), dt.date(2025, 6, 30), dt.date(2025, 9, 30))
    trimestrales = [documento(formulario="10-Q", fin=f, meses=3 * n, ventas=25.0 * n, anio_fiscal=2025,
                              periodo_fiscal=f"Q{n}") for n, f in enumerate(cierres, start=1)]
    return [*trimestrales, documento(anio_fiscal=2025, periodo_fiscal="FY")]


# ---- análisis financiero

CIERRES = dt.date(2024, 12, 31), dt.date(2025, 12, 31)
# betas apalancadas cuya beta desapalancada y corregida por efectivo es 1 en 2024, y 2 en 2025 (Advertising, 0.5)
BETAS = {a: {"Advertising": 0.63, "Machinery": b, "Total Market": 1.26} for a, b in ((2024, 1.26), (2025, 2.52))}


@pytest.fixture
def dos_anios(monkeypatch):
    """Un año con ventas de 100 y otro de 200, con deuda de 10 y datos de mercado fijos."""
    docs = []
    for cierre, ventas in zip(CIERRES, (100.0, 200.0), strict=True):
        d = documento(fin=cierre, ventas=ventas, anio_fiscal=cierre.year, periodo_fiscal="FY", presentado=cierre)
        esf, er = d.estado("ESF"), d.estado("ER")
        esf.buscar("Cuentas por pagar comerciales").valores = [5.0]
        esf.filas.insert(4, fila("Long-term debt", 10.0, estandar="Deuda a largo plazo"))
        esf.filas.append(fila("Total equity", 35.0, estandar="Total patrimonio"))
        esf.filas.insert(2, fila("Total current assets", 40.0, estandar="Total activo corriente"))
        esf.filas.insert(6, fila("Total current liabilities", 20.0, estandar="Total pasivo corriente"))
        er.filas.append(fila("Interest expense", -1.0, estandar="Gastos por intereses"))
        er.filas.append(fila("Diluted", 10e6, estandar="Acciones promedio ponderadas diluidas", unidad="acciones"))
        docs.append(d)
    datos = {c: Mercado(tasa_libre=Dato(0.04, "Tesoro"), prima=Dato(0.05, "Damodaran"), beta=Dato(1.0),
                        precio=Dato(9.0), divisiones=Dato(1.0)) for c in CIERRES}
    monkeypatch.setattr(mercado, "consultar", lambda *_: (datos, []))
    monkeypatch.setattr(damodaran, "tabla_para", lambda fecha: tabla(fecha.year, BETAS[fecha.year]))
    monkeypatch.setattr(damodaran, "industria", lambda *_: ("Machinery", "Acme Inc. (NYSE:ACME)"))
    return docs
