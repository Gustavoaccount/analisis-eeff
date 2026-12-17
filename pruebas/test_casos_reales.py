"""Maneras de presentar las cuentas que dieron problemas con informes reales.

Cada prueba reproduce, con datos inventados, lo que hace la empresa que se menciona.
"""
import datetime as dt

import pytest
from conftest import documento, fila

from extractor import analisis, paginas_r
from extractor.estandar import estandarizar
from extractor.modelos import EstadoFinanciero, Periodo
from extractor.verificacion import verificar_documento

CIERRE = dt.date(2025, 12, 31)


def pagina(*filas, titulo="Estado - USD ($) $ in Millions", columnas=("Dec. 31, 2025", "Dec. 31, 2024")):
    """Página de la SEC.  Cada fila es (nombre, concepto, tipo de dato, valores…)."""
    cabecera = "".join(f'<th class="th">{c}</th>' for c in columnas)
    cuerpo = "".join(
        f'<tr class="re"><td class="pl"><a onclick="Show(\'defref_us-gaap_{concepto}\', window)">{nombre}</a></td>'
        + "".join(f'<td class="nump">{v}</td>' for v in valores) + "</tr>" for nombre, concepto, _, *valores in filas)
    fichas = "".join(
        f'<table id="defref_us-gaap_{concepto}"><tr><td><strong> Data Type:</strong></td><td>{tipo}</td></tr></table>'
        for _, concepto, tipo, *_ in filas)
    return (f'<table class="report"><tr><th class="tl"><strong>{titulo}</strong></th>{cabecera}</tr>{cuerpo}</table>'
            f"{fichas}").encode()


DINERO, ACCIONES, POR_ACCION = "xbrli:monetaryItemType", "xbrli:sharesItemType", "dtr-types:perShareItemType"


def test_la_unidad_es_la_que_declara_la_sec():
    """Alphabet y Reddit nombran el «par value per share» en partidas que son dinero."""
    est = paginas_r.leer_estado(pagina(
        ("Class A stock, $0.001 par value per share", "CommonStockValue", DINERO, "93,126", "84,800"),
        ("Issued shares", "CommonStockSharesOutstanding", ACCIONES, "500", "490"),
        ("Par value", "CommonStockParOrStatedValuePerShare", POR_ACCION, "0.01", "0.01")), "ESF", "Balance")
    assert [f.unidad for f in est.filas] == ["monetario", "acciones", "por_accion"]


def test_acciones_declaradas_sin_decir_que_son_millones():
    """McDonald's."""
    filas = [("Net income", "NetIncomeLoss", DINERO, "8,223", "8,469"),
             ("Earnings per share-diluted", "EarningsPerShareDiluted", POR_ACCION, "11.39", "11.56"),
             ("Weighted-average shares-diluted", "WeightedAverageNumberOfDilutedSharesOutstanding", ACCIONES, "721.9",
              "732.3")]
    est = paginas_r.leer_estado(pagina(*filas), "ER", "Income", "10-K")
    acciones = est.filas[2]
    assert acciones.valores[0] * acciones.multiplicador(est) == pytest.approx(721.9e6)
    assert acciones.multiplicador_sec(est) == 1                               # así está en los datos oficiales
    assert "millones" in est.avisos[0]

    filas[2] = (*filas[2][:3], "721,900,000", "732,300,000")
    est = paginas_r.leer_estado(pagina(*filas), "ER", "Income", "10-K")
    assert est.escala_acciones == 1 and est.avisos == []


def test_columna_que_solo_trae_el_efectivo_inicial():
    """AMD."""
    texto = pagina(
        ("Net cash provided by operating activities", "NetCashProvidedByUsedInOperatingActivities", DINERO, "10", "20",
         ""),
        ("Net increase in cash", "CashPeriodIncreaseDecrease", DINERO, "10", "20", ""),
        ("Cash at beginning of year", "CashCashEquivalents", DINERO, "45", "", "25"),
        ("Cash at end of year", "CashCashEquivalents", DINERO, "55", "45", "25"),
        columnas=("Dec. 31, 2025", "Dec. 31, 2024", "Dec. 31, 2023")).decode()
    # las dos primeras columnas son de 12 meses y la tercera, un saldo
    texto = texto.replace("<tr><th class=\"tl\">", '<tr><th class="tl">', 1).replace(
        '</strong></th><th class="th">', '</strong></th><th class="th" colspan="2">12 Months Ended</th>'
        '<th class="th"></th></tr><tr><th class="th">', 1)
    est = paginas_r.leer_estado(texto.encode(), "EFE", "Cash flows", "10-K")
    assert [(p.fin.year, p.meses) for p in est.periodos] == [(2025, 12), (2024, 12)]
    assert est.buscar("Efectivo al inicio del período").valores == [45, 25]


def test_el_total_vale_mas_que_sus_partes():
    """AMD separa la amortización dentro del costo de ventas."""
    est = paginas_r.leer_estado(pagina(
        ("Cost of sales", "CostOfGoodsAndServicesSold", DINERO, "80", "70"),
        ("Amortization of intangibles", "Amortization", DINERO, "9", "8"),
        ("Total cost of sales", "CostOfRevenue", DINERO, "89", "78")), "ER", "Income", "10-K")
    assert est.buscar("Costo de ventas").valores == [89, 78]


def test_un_solo_estado_de_resultados_e_integrales():
    """T-Mobile."""
    def indice(*titulos):
        return "".join(f"<Report><HtmlFileName>R{n}.htm</HtmlFileName><ShortName>{t}</ShortName>"
                       "<MenuCategory>Statements</MenuCategory></Report>" for n, t in enumerate(titulos))
    integral = "Consolidated Statements of Comprehensive Income"
    assert [e[0] for e in paginas_r.estados_del_indice(indice("Consolidated Balance Sheets", integral))] == [
        "ESF", "ER"]
    assert [e[0] for e in paginas_r.estados_del_indice(indice("Consolidated Statements of Income", integral))] == [
        "ER", "ERI"]


def test_avisa_si_un_estado_no_se_pudo_descargar():
    """Starbucks, un día en que la SEC falló: salía en verde."""
    doc = documento(origen="SEC")
    verificar_documento(doc)
    assert doc.semaforo() == "ok"
    doc.no_leidos.append("Comprehensive Income")
    verificar_documento(doc)
    assert doc.semaforo() == "revisar" and "Comprehensive Income" in doc.pruebas[-1].detalle + "".join(
        p.detalle for p in doc.pruebas)


def test_utilidad_neta_con_y_sin_no_controladoras():
    """Merck y Linde parten de una en un estado y de la otra en el otro: no es un error."""
    doc = documento(origen="SEC")
    neta = doc.estado("ER").buscar("Utilidad neta").valores[0]
    doc.estado("ER").filas.append(fila("Net income including noncontrolling interests", neta + 10))
    integral = EstadoFinanciero("ERI", "Comprehensive income", escala=10**6, periodos=[Periodo(CIERRE, 12)], filas=[
        fila("Net income", neta + 10, estandar="Utilidad neta")])
    doc.estados.append(integral)
    assert not [p for p in verificar_documento(doc) if p.resultado != "ok"]
    integral.filas[0].valores = [neta + 20]
    assert [p.resultado for p in verificar_documento(doc) if p.resultado != "ok"] == ["error"]


def test_se_resta_el_efectivo_de_activos_para_la_venta():
    """3M."""
    doc = documento(origen="SEC")
    efe = doc.estado("EFE")
    k = efe.filas.index(efe.buscar("Aumento (disminución) neto de efectivo"))
    efe.filas.insert(k + 1, fila("Less: net increase in cash classified within assets held for sale", 4.0))
    efe.buscar("Efectivo al inicio del período").valores[0] += 4
    assert not [p for p in verificar_documento(doc) if p.resultado == "error"]


@pytest.mark.parametrize("tipo, etiqueta, cuenta", [
    ("ESF", "Long-term Debt, Current Maturities", "Deuda a corto plazo (porción corriente)"),
    ("ESF", "Long-term Debt, Excluding Current Maturities", "Deuda a largo plazo"),
    ("ESF", "Long-term debt, less current portion", "Deuda a largo plazo"),
    ("ER", "Total operating revenues", "Ingresos totales"),
    ("ER", "Interest and debt expense", "Gastos por intereses"),
    ("ER", "Income taxes", "Impuesto a la renta")])
def test_nombres_de_cuentas(tipo, etiqueta, cuenta):
    assert estandarizar(tipo, "", etiqueta) == cuenta


# ---- análisis financiero

def partida(etiqueta, concepto, valor, **opciones):
    f = fila(etiqueta, valor, **opciones)
    f.etiqueta_xbrl = [concepto]
    return f


def empresa(*, quitar=(), esf=(), er=()):
    doc = documento(anio_fiscal=2025, periodo_fiscal="FY")
    doc.estado("ESF").filas += esf
    doc.estado("ER").filas = [f for f in doc.estado("ER").filas if f.estandar not in quitar] + list(er)
    return analisis.preparar([doc])[0]


def cifra(e, clave):
    return sum(e.valor(k, 0) for k in e.hallazgos[clave][0].partidas)


def test_deuda_con_otros_nombres():
    """Oracle: faltaba toda su deuda a largo plazo."""
    e = empresa(esf=[partida("Notes payable and other borrowings, current", "NotesPayableCurrent", 7.0),
                     partida("Notes payable and other borrowings, non-current", "LongTermNotesAndLoans", 122.0)])
    assert (cifra(e, "deuda_corta"), cifra(e, "deuda_larga")) == (7, 122)
    assert analisis.avisos_de_datos(e) == []


def test_avisa_si_parece_que_falta_deuda_o_la_tasa_no_es_creible():
    e = empresa(esf=[partida("Long-term debt", "LongTermDebtNoncurrent", 10.0),
                     partida("Special borrowings", "AlgoPropio", 30.0),
                     partida("Available-for-sale debt securities", "OtraCosa", 30.0)],
                er=[partida("Interest expense", "InterestExpense", 5.0, estandar="Gastos por intereses")])
    avisos = analisis.avisos_de_datos(e)
    assert len(avisos) == 2
    assert "«Special borrowings»" in avisos[0] and "securities" not in avisos[0]
    assert "50%" in avisos[1]


def test_ebit_aproximado_si_no_hay_utilidad_operativa_ni_intereses():
    """Eli Lilly."""
    e = empresa(quitar=("Utilidad operativa",))
    ebit = analisis.POR_CLAVE["ebit"]
    assert e.como_se_calcula(ebit, 0) == ebit.aproximada
    assert "aproximado" in analisis.avisos_de_datos(e)[0]
    e = empresa(quitar=("Utilidad operativa",), er=[partida("Interest expense", "InterestExpense", 1.0)])
    assert e.como_se_calcula(ebit, 0) == ebit.derivada


def test_acciones_presentadas_por_clase():
    """Visa: se usa la clase con más acciones, que supone convertidas las demás."""
    def clase(nombre, acciones, utilidad):
        return [partida("Diluted shares", "WeightedAverageNumberOfDilutedSharesOutstanding", acciones, desglose=True,
                        unidad="acciones", seccion=nombre),
                partida("Diluted EPS", "EarningsPerShareDiluted", utilidad, desglose=True, unidad="por_accion",
                        seccion=nombre)]
    e = empresa(er=[*clase("Class B", 5e6, 4.0), *clase("Class A", 20e6, 0.75)])
    assert (cifra(e, "acciones"), cifra(e, "upa")) == (20, 0.75)
