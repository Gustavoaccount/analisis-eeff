import datetime as dt
import urllib.error

import pytest
from conftest import documento

from extractor import edgar, impreso, paginas_r, sec

FIN = dt.date(2025, 12, 31)


# ---- descarga

@pytest.mark.parametrize("url", ["https://example.com/x", "http://www.sec.gov/x", "https://sec.gov.example.com/x",
                                 "file:///etc/passwd"])
def test_el_correo_solo_se_envia_a_la_sec(url):
    with pytest.raises(ValueError, match="ajena"):
        sec.descargar(url, "correo@example.com")


def test_reintenta_si_el_servidor_falla(monkeypatch):
    intentos = []

    def falla_dos_veces(peticion, _espera):
        intentos.append(peticion.get_header("User-agent"))
        if len(intentos) < 3:
            raise urllib.error.HTTPError(peticion.full_url, 503, "", None, None)
        return b"ok"
    monkeypatch.setattr(sec, "_pedir", falla_dos_veces)
    monkeypatch.setattr(sec.time, "sleep", lambda _: None)
    assert sec.descargar("https://www.sec.gov/prueba", "a@example.com", guardar=False) == b"ok"
    assert intentos == ["ExtractorEEFF a@example.com"] * 3


# ---- comparación con los datos oficiales

XBRL = b"""<xbrl xmlns:us-gaap="x"><context id="a"><period><startDate>2025-01-01</startDate><endDate>2025-12-31</endDate>
</period></context><unit id="u"><measure>iso4217:USD</measure></unit>
<us-gaap:Revenues contextRef="a" unitRef="u">90000000</us-gaap:Revenues>
<us-gaap:CostOfRevenue contextRef="a" unitRef="u">60000000</us-gaap:CostOfRevenue></xbrl>"""


def test_corregir_una_cifra_quita_la_diferencia(monkeypatch):
    doc = documento()
    monkeypatch.setattr(sec, "obtener_hechos", lambda *_: (sec.hechos_de_instancia(XBRL), "prueba"))
    sec.verificar_con_sec(doc)
    er, ventas = doc.estado("ER"), doc.estado("ER").buscar("Ingresos totales")
    assert (ventas.sec, ventas.valor_sec) == (["diferencia"], {0: 90.0})
    assert er.buscar("Costo de ventas").sec == ["coincide"]
    assert doc.semaforo() == "error"

    sec.corregir_celda(doc, er, ventas, 0, 90.0)
    assert ventas.sec == ["coincide"] and ventas.editadas == {0}
    assert doc.semaforo() == "ok"


# ---- páginas R

PAGINA_R = b"""<table class="report"><tr><th class="tl"><strong>Income - CAD ($)<br>shares in Thousands, $ in Millions</strong></th>
<th class="th" colspan="3">3 Months Ended</th><th class="th" colspan="2">9 Months Ended</th></tr>
<tr><th class="th" colspan="2">Sep. 30, 2025</th><th class="th">Sep. 30, 2024</th><th class="th">Sep. 30, 2025</th>
<th class="th">Sep. 30, 2024</th></tr>
<tr class="re"><td class="pl"><a onclick="Show('defref_us-gaap_Revenues', window)">Net revenue</a></td><td class="nump">$ 10</td>
<td class="fn">[1]</td><td class="nump">8</td><td class="nump">30</td><td class="nump">24</td></tr>
<tr class="ro"><td class="pl"><a onclick="Show('defref_us-gaap_CostOfRevenue', window)">Cost of sales</a></td><td class="nump">6</td>
<td class="fn"></td><td class="nump">5</td><td class="nump">18</td><td class="nump">15</td></tr>
<tr class="re"><td class="pl"><a onclick="Show('defref_us-gaap_WeightedAverageNumberOfSharesOutstandingBasic', window)">
Basic (in shares)</a></td><td class="nump">100</td><td class="fn"></td><td class="nump">100</td><td class="nump">100</td>
<td class="nump">100</td></tr></table>"""


def test_leer_pagina_r_con_notas_al_pie():
    est = paginas_r.leer_estado(PAGINA_R, "ER", "Income", "10-Q")
    assert [p.meses for p in est.periodos] == [3, 3, 9, 9]
    assert (est.escala, est.escala_acciones, est.moneda) == (10**6, 1000, "CAD")
    assert est.buscar("Ingresos totales").valores == [10, 8, 30, 24]
    assert est.filas[2].unidad == "acciones" and est.filas[2].etiqueta == "Basic"


@pytest.mark.parametrize(("texto", "escala", "acciones"), [
    ("X - USD ($) $ in Thousands", 1000, 1),
    ("X (USD $)In Millions, unless otherwise specified", 10**6, 10**6),
    ("X (USD $)In Millions, except Share data, unless otherwise specified", 10**6, 1),
    ("X - JPY (¥) ¥ in Millions", 10**6, 1),
    ("X - USD ($)", 1, 1),
])
def test_unidades(texto, escala, acciones):
    est = paginas_r.EstadoFinanciero("ER", "X")
    paginas_r._leer_unidades(est, texto)
    assert (est.escala, est.escala_acciones) == (escala, acciones)


# ---- signos del informe impreso

@pytest.mark.parametrize(("celda", "negativo"), [
    ("<td>(1,118</td><td>)</td>", True), ("<td>$ (1,118)</td>", True), ("<td>1,118</td>", False),
    ("<td>(1,118 shares)</td>", False), ("<td>-1,118</td>", True), ("<td>2021 - 1,118</td>", False),
    ("<td>&#8722;1,118</td>", True),
])
def test_negativo_impreso(celda, negativo):
    html = f"<table><tr><td>Purchases</td>{celda}</tr></table>"
    inicio = html.index("1,118")
    assert impreso._negativo_impreso(html, inicio, inicio + 5) is negativo


# ---- año fiscal

def test_el_anio_fiscal_se_asigna_por_fechas():
    """NVIDIA rotuló como 2020 dos trimestres de su año fiscal 2021."""
    e = edgar.Empresa(1, "X", "X")

    def informe(formulario, fin, anio, periodo):
        return edgar.Informe(e, formulario, fin, fin, "", "", anio, periodo)
    q1, q3 = informe("10-Q", dt.date(2020, 4, 26), 2020, "Q1"), informe("10-Q", dt.date(2020, 10, 25), 2021, "Q3")
    edgar._ordenar_por_anio_fiscal([informe("10-K", dt.date(2020, 1, 26), 2020, "FY"), q1, q3,
                                    informe("10-K", dt.date(2021, 1, 31), 2021, "FY")])
    assert (q1.anio_fiscal, q1.periodo_fiscal, q1.declarado) == (2021, "Q1", "año fiscal 2020 Q1")
    assert (q3.anio_fiscal, q3.periodo_fiscal, q3.declarado) == (2021, "Q3", "")
