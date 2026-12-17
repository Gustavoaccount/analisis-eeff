import datetime as dt

import pytest
from betas_ejemplo import tabla
from calculadora import Libro
from conftest import documento, fila
from openpyxl import load_workbook

from extractor import analisis, damodaran, hojas_analisis, mercado, precios, red
from extractor.mercado import Dato, Mercado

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


def libro(docs, tmp_path, **opciones):
    ruta, avisos = hojas_analisis.exportar(docs, str(tmp_path / "a.xlsx"), **opciones)
    return Libro(load_workbook(ruta)), avisos


def test_ratios(dos_anios, tmp_path):
    hoja, avisos = libro(dos_anios, tmp_path)
    assert avisos == []

    def ratio(nombre):
        return hoja.fila("ACME Ratios", nombre)
    assert ratio("Liquidez corriente") == [2, 2]
    assert ratio("Prueba ácida") == [1, 1]                                    # (40 − 20) ÷ 20
    assert ratio("Margen operativo") == pytest.approx([0.2, 0.2])
    assert ratio("ROE") == pytest.approx([15 / 35, 30 / 35])
    assert ratio("Cobertura de intereses") == pytest.approx([20, 40])         # el gasto venía en negativo
    assert ratio("Días de inventario") == pytest.approx([20 / 60 * 365, 20 / 120 * 365])
    assert ratio("Días de cobro") == ["", ""]                                 # no presenta cuentas por cobrar


def test_dupont_reproduce_el_roe_y_explica_su_cambio(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    roe = hoja.fila("ACME DuPont", "Comprobación: Utilidad neta ÷ Patrimonio")
    for repeticion in (0, 1):                                                 # tres y cinco factores
        assert hoja.fila("ACME DuPont", "ROE = producto de los factores", repeticion) == pytest.approx(roe)
    efectos = [hoja.fila("ACME DuPont", n)[1] for n in
               ("Por el margen neto", "Por la rotación del activo", "Por el apalancamiento")]
    assert sum(efectos) == pytest.approx(roe[1] - roe[0])
    assert efectos == pytest.approx([0, roe[1] - roe[0], 0])                  # solo cambió la rotación


def test_vertical_y_horizontal(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    assert hoja.fila("ACME Vertical", "Cost of sales") == pytest.approx([0.6, 0.6])
    assert hoja.fila("ACME Vertical", "Inventories") == pytest.approx([0.4, 0.4])
    assert hoja.fila("ACME Horizontal", "Net sales") == [None, pytest.approx(1.0)]


def test_wacc_y_eva(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    assert hoja.fila("ACME WACC", "Capitalización bursátil") == pytest.approx([90, 90])
    # Hamada, con la tabla de cada año: beta sin deuda × [1 + (1 − 21%) × 10 ÷ 90]
    betas = [1 * (1 + 0.79 / 9), 2 * (1 + 0.79 / 9)]
    assert hoja.fila("ACME WACC", "Beta de la industria reapalancada") == pytest.approx(betas)
    assert hoja.fila("ACME WACC", "Beta usada") == pytest.approx(betas)
    # la deuda cuesta 1 ÷ 10 = 10%, y 7.9% después de impuestos; los pesos son 90% y 10%
    wacc = [0.9 * (0.04 + b * 0.05) + 0.1 * 0.10 * 0.79 for b in betas]
    assert hoja.fila("ACME WACC", "WACC") == pytest.approx(wacc)
    nopat, capital = 20 * 0.79, 10 + 35 - 30                                  # deuda + patrimonio − efectivo
    assert hoja.fila("ACME EVA", "ROIC")[0] == pytest.approx(nopat / capital)
    assert hoja.fila("ACME EVA", "EVA")[0] == pytest.approx(nopat - capital * wacc[0])


def celda(hoja, concepto, anio=0):
    ws = hoja.wb["ACME WACC"]
    return next(f[1 + anio] for f in ws.iter_rows(min_row=6) if f[0].value == concepto)


def test_se_puede_elegir_la_beta_de_la_empresa_y_otra_industria(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    wacc_empresa = 0.9 * (0.04 + 1 * 0.05) + 0.1 * 0.10 * 0.79
    assert hoja.fila("ACME WACC", "Con la beta de la empresa") == pytest.approx([wacc_empresa] * 2)
    assert hoja.fila("ACME WACC", "Con la beta de la industria") == hoja.fila("ACME WACC", "WACC")
    celda(hoja, "¿Qué beta usar? (1 = industria, 0 = empresa)").value = 0
    celda(hoja, "Industria", 1).value = "Advertising"
    hoja.cache.clear()
    assert hoja.fila("ACME WACC", "Beta usada") == pytest.approx([1, 0.5 * (1 + 0.79 / 9)])
    assert hoja.fila("ACME WACC", "WACC")[0] == pytest.approx(wacc_empresa)


def test_las_tablas_de_betas_van_al_final_como_las_publica_damodaran(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    assert hoja.wb.sheetnames[-3:] == ["Betas 2024", "Betas 2025", "Explanations & FAQ"]
    ws = hoja.wb["Betas 2025"]
    assert [ws.cell(r, 1).value for r in range(4, 8)] == ["Industry  Name", "Advertising", "Machinery", "Total Market"]
    assert ws["H6"].value == "=F6/(1-G6)"
    listas = hoja.wb["ACME WACC"].data_validations.dataValidation
    assert {(v.formula1, str(v.sqref)) for v in listas if v.type == "list"} == {
        (f"='Betas {anio}'!$A$5:$A$7", celda(hoja, "Industria", n).coordinate) for n, anio in enumerate(BETAS)}


def test_cambiar_la_tasa_en_la_hoja_de_damodaran_cambia_el_wacc(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    antes = hoja.fila("ACME WACC", "WACC")
    assert hoja.wb["Betas 2025"].data_validations.dataValidation[0].formula1 == '"Marginal,Effective"'
    hoja.wb["Betas 2025"]["F2"].value = "Effective"                           # que en el ejemplo es 0%
    hoja.cache.clear()
    assert hoja.fila("ACME WACC", "Beta desapalancada de la industria") == pytest.approx([1, 2.52 / 1.5 / 0.9])
    despues = hoja.fila("ACME WACC", "WACC")
    assert despues[0] == antes[0] and despues[1] < antes[1]


@pytest.mark.parametrize("caso", ["sin tablas", "sin lista", "no figura", "sin dato en 2025"])
def test_sin_beta_de_industria_se_usa_la_de_la_empresa(dos_anios, tmp_path, monkeypatch, caso):
    def falla(*_):
        raise RuntimeError("caído")
    if caso == "sin dato en 2025":
        monkeypatch.setattr(damodaran, "tabla_para",
                            lambda f: tabla(f.year, BETAS[2024] | ({"Machinery": None} if f.year == 2025 else {})))
    else:
        monkeypatch.setattr(damodaran, "tabla_para" if caso == "sin tablas" else "industria",
                            (lambda *_: ("", "")) if caso == "no figura" else falla)
    hoja, avisos = libro(dos_anios, tmp_path)
    assert len(avisos) == 1 and "beta de la empresa" in avisos[0]
    assert hoja.fila("ACME WACC", "Beta usada")[1] == pytest.approx(1)
    assert hoja.fila("ACME WACC", "WACC")[1] > 0
    assert ("Betas 2025" in hoja.wb.sheetnames) == (caso != "sin tablas")


def test_sin_datos_de_mercado_las_formulas_quedan_vacias(dos_anios, tmp_path, monkeypatch):
    monkeypatch.setattr(mercado, "consultar", lambda *_: ({c: Mercado() for c in CIERRES}, ["sin conexión"]))
    hoja, avisos = libro(dos_anios, tmp_path)
    assert avisos == ["sin conexión"]
    assert hoja.fila("ACME WACC", "WACC") == ["", ""] == hoja.fila("ACME EVA", "EVA")
    assert hoja.fila("ACME EVA", "ROIC")[0] > 0                               # no depende del mercado


def test_se_puede_generar_sin_internet(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path, con_mercado=False)
    assert "ACME WACC" not in hoja.wb.sheetnames and "ACME Ratios" in hoja.wb.sheetnames
    assert not any(n.startswith("Betas") for n in hoja.wb.sheetnames)


def test_una_entidad_financiera_no_lleva_wacc(dos_anios, tmp_path):
    for d in dos_anios:
        esf = d.estado("ESF")
        esf.filas = [f for f in esf.filas if f.estandar != "Total activo corriente"]
        esf.filas[0].etiqueta_xbrl = ["Deposits"]
    hoja, avisos = libro(dos_anios, tmp_path)
    assert "ACME WACC" not in hoja.wb.sheetnames
    assert "entidad financiera" in avisos[0]


def test_hace_falta_un_informe_anual(tmp_path):
    with pytest.raises(ValueError, match="10-K"):
        hojas_analisis.exportar([documento(formulario="10-Q")], str(tmp_path / "a.xlsx"))


def test_avisa_si_las_acciones_no_cuadran_con_la_utilidad_por_accion(dos_anios):
    er = dos_anios[0].estado("ER")
    er.filas.append(fila("Diluted", 1.5, estandar="Utilidad por acción diluida", unidad="por_accion"))
    assert analisis.avisos_de_datos(analisis.preparar(dos_anios)[0]) == []    # 15 ÷ 10 = 1.5
    er.filas[-2].valores = [2e6]
    assert "da 7.50" in analisis.avisos_de_datos(analisis.preparar(dos_anios)[0])[0]


def test_la_deuda_que_solo_aparece_por_divisiones_se_suma(dos_anios):
    esf = dos_anios[0].estado("ESF")
    esf.filas = [f for f in esf.filas if f.estandar != "Deuda a largo plazo"]
    for valor in (6.0, 4.0):
        f = fila("Long-term debt due after one year", valor, desglose=True)
        f.etiqueta_xbrl = ["LongTermDebtNoncurrent"]
        esf.filas.append(f)
    e = analisis.preparar(dos_anios[:1])[0]
    assert [e.valor(k, 0) for k in e.hallazgos["deuda_larga"][0].partidas] == [10]


# ---- datos de mercado

def test_la_tasa_es_la_ultima_publicada(monkeypatch):
    csv = b'Date,"1 Mo","10 Yr"\n12/31/2025,4.0,4.18\n12/26/2025,4.0,4.14\n'
    monkeypatch.setattr(red, "obtener", lambda _: csv)
    monkeypatch.setattr(mercado, "_cache", {})
    dato = mercado.tasa_libre_de_riesgo(dt.date(2025, 12, 28))
    assert dato.valor == 0.0414 and dato.fuente.endswith("26/12/2025")


def test_la_prima_nunca_es_posterior_al_cierre(monkeypatch):
    pagina = b"<table><tr><td>Year</td><td>Implied ERP (FCFE)</td></tr><tr><td>2024</td><td>4.33%</td></tr>" \
             b"<tr><td>2025</td><td>4.23%</td></tr></table>"
    monkeypatch.setattr(red, "obtener", lambda _: pagina)
    monkeypatch.setattr(mercado, "_cache", {})
    assert mercado.prima_de_riesgo(dt.date(2025, 9, 27)).valor == 0.0433
    assert mercado.prima_de_riesgo(dt.date(2025, 12, 27)).valor == 0.0423


def test_un_fallo_de_una_fuente_no_impide_las_demas(monkeypatch):
    def falla(*_):
        raise RuntimeError("caído")
    monkeypatch.setattr(mercado, "tasa_libre_de_riesgo", falla)
    monkeypatch.setattr(mercado, "prima_de_riesgo", lambda _: Dato(0.05))
    monkeypatch.setattr(precios, "precios_para", lambda _, fechas: {f: (9.0, f) for f in fechas})
    monkeypatch.setattr(precios, "divisiones", lambda *_: [(dt.date(2026, 6, 1), 2.0)])
    monkeypatch.setattr(precios, "betas", lambda _, fechas: dict.fromkeys(fechas, (1.2, 60)))
    datos, avisos = mercado.consultar("X", {CIERRES[1]: dt.date(2026, 2, 1)})
    m = datos[CIERRES[1]]
    assert (m.tasa_libre.valor, m.prima.valor, m.divisiones.valor, m.beta.valor) == (None, 0.05, 2.0, 1.2)
    assert len(avisos) == 1 and "caído" in avisos[0]


def test_beta(monkeypatch):
    """Una acción que siempre se mueve el doble que el mercado tiene beta 2, aun con cambio de horario."""
    def grafico(simbolo, *_):
        marcas, precios_mes, p = [], [], 100.0
        for n in range(72):
            anio, mes = 2020 + n // 12, n % 12 + 1
            verano = 4 <= mes <= 10
            marcas.append(dt.datetime(anio, mes, 1, 4 if verano else 5, tzinfo=dt.timezone.utc).timestamp())
            p *= 1 + (0.02 if n % 3 else -0.03) * (2 if simbolo == "X" else 1)
            precios_mes.append(p)
        return {"meta": {"gmtoffset": -18000}, "timestamp": marcas,
                "indicators": {"adjclose": [{"adjclose": precios_mes}]}}
    monkeypatch.setattr(precios, "_grafico", grafico)
    assert precios.betas("X", [dt.date(2025, 12, 31)]) == {dt.date(2025, 12, 31): (2.0, 60)}
    assert precios.betas("X", [dt.date(2021, 6, 30)])[dt.date(2021, 6, 30)][0] is None      # poca historia


def test_factor_de_divisiones():
    lista = [(dt.date(2021, 7, 20), 4.0), (dt.date(2024, 6, 10), 10.0)]
    assert precios.factor_de_divisiones(lista, dt.date(2021, 2, 26)) == 40
    assert precios.factor_de_divisiones(lista, dt.date(2024, 2, 21)) == 10
    assert precios.factor_de_divisiones(lista, dt.date(2025, 2, 26)) == 1
