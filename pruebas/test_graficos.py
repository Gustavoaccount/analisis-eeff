"""Hoja «Gráficos»: lo que dice a quien no sabe de finanzas."""
import pytest
from conftest import fila
from test_analisis import libro

from extractor import hojas_graficos

GRAFICOS = "ACME Gráficos"
PREGUNTAS = {"¿Vende": "ventas", "¿En": "reparto", "¿Gana": "ganancia", "¿Puede": "pagos", "¿De": "duenos",
             "¿Vale": "valor"}


def leer(hoja):
    """({pregunta: conclusión}, [(respuesta del semáforo, detalle)])."""
    ws = hoja.wb[GRAFICOS]
    frases = {}
    for f in range(hojas_graficos.FILA_PANELES, hojas_graficos.FILA_DATOS - 2):
        for columna in "BH":
            texto = ws[f"{columna}{f}"].value
            if str(texto).startswith("¿"):
                frases[PREGUNTAS[texto.split()[0]]] = hoja.valor(GRAFICOS, f"{columna}{f + 1}")
    semaforo = [(hoja.valor(GRAFICOS, f"{c}5"), hoja.valor(GRAFICOS, f"{c}6")) for c in "BDFIK" if ws[f"{c}5"].value]
    return frases, semaforo


def celda_de(hoja, concepto, columna="H"):
    ws = hoja.wb[GRAFICOS]
    return ws[f"{columna}{next(f[1].row for f in ws.iter_rows() if f[1].value == concepto)}"]


def test_es_la_primera_hoja_y_cabe_en_una_pagina(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    ws = hoja.wb[GRAFICOS]
    assert hoja.wb.sheetnames[0] == GRAFICOS == hoja.wb.active.title
    assert len(ws._charts) == 6 and ws.print_area.endswith("$L$46")
    assert ws.page_setup.fitToWidth == ws.page_setup.fitToHeight == 1 and ws.sheet_properties.pageSetUpPr.fitToPage


def test_conclusiones_de_una_empresa_que_va_bien(dos_anios, tmp_path):
    frases, semaforo = leer(libro(dos_anios, tmp_path)[0])
    assert frases == {
        "ventas": "Sí: vende 100% más que en 2024", "reparto": "De cada $100 que vende, gana $15",
        "ganancia": "Sí: gana 100% más que en 2024", "pagos": "Sí: tiene $2.00 por cada $1 que debe pagar",
        "duenos": "$70 de cada $100 son de los dueños", "valor": "Sí: rinde más de lo que cuesta"}
    assert [s[0] for s in semaforo] == ["✔ Crece", "✔ Gana dinero", "✔ Puede pagar", "✔ Deuda manejable",
                                        "✔ Crea valor"]
    assert [s[1] for s in semaforo][:4] == ["Ventas: +100.0% al año", "$15 de cada $100", "$2.00 por cada $1",
                                            "Más efectivo que deuda"]


def test_conclusiones_de_una_empresa_que_va_mal(dos_anios, tmp_path):
    antes, ahora = dos_anios
    antes.estado("ER").buscar("Ingresos totales").valores = [400.0]
    ahora.estado("ER").buscar("Utilidad neta").valores = [-50.0]
    ahora.estado("ER").buscar("Utilidad operativa").valores = [-40.0]
    ahora.estado("ESF").buscar("Total patrimonio").valores = [-5.0]
    ahora.estado("ESF").buscar("Total pasivo corriente").valores = [100.0]
    ahora.estado("ESF").buscar("Deuda a largo plazo").valores = [90.0]
    hoja, _ = libro(dos_anios, tmp_path)
    frases, semaforo = leer(hoja)
    assert frases == {
        "ventas": "No: vende 50% menos que en 2024", "reparto": "Por cada $100 que vende, pierde $25",
        "ganancia": "No: perdió dinero en 2025", "pagos": "No le alcanza: tiene $0.40 por cada $1 que debe pagar",
        "duenos": "Debe más de lo que tiene: $110 por cada $100", "valor": "No: rinde menos de lo que cuesta"}
    assert [s[0][0] for s in semaforo] == ["✖"] * 5
    assert semaforo[3][1] == "Hoy no genera para pagarla"
    # la pérdida va en su propia serie, la roja, y no en la azul
    filas = [f[1].row for f in hoja.wb[GRAFICOS].iter_rows() if f[1].value in ("Último año", "Pérdidas")][2:]
    assert [hoja.valor(GRAFICOS, f"I{f}") for f in filas] == [0, -50]


def test_el_reparto_de_100_dolares_suma_100(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    partes = {n: hoja.valor(GRAFICOS, celda_de(hoja, n).coordinate) for n in
              ("Ganancia", "Impuestos", "Costo de ventas", "Operar el negocio y otros")}
    assert partes["Costo de ventas"] == pytest.approx(60) and sum(partes.values()) == pytest.approx(100)


def test_cambiar_un_criterio_cambia_el_semaforo_y_la_frase(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios, tmp_path)
    celda_de(hoja, "Disponible por cada $1 que vence en el año").value = 3
    hoja.cache.clear()
    frases, semaforo = leer(hoja)
    assert semaforo[2][0] == "⚠ Paga justo" and frases["pagos"].startswith("Va justa")


def test_un_banco_solo_lleva_los_graficos_que_se_entienden(dos_anios, tmp_path):
    for d in dos_anios:
        esf = d.estado("ESF")
        esf.filas = [f for f in esf.filas if f.estandar != "Total activo corriente"]
        esf.filas[0].etiqueta_xbrl = ["Deposits"]
    hoja, _ = libro(dos_anios, tmp_path)
    frases, semaforo = leer(hoja)
    assert set(frases) == {"ventas", "reparto", "ganancia", "duenos"} and len(semaforo) == 2


def test_con_un_solo_anio_y_sin_internet(dos_anios, tmp_path):
    hoja, _ = libro(dos_anios[1:], tmp_path, con_mercado=False)
    frases, _ = leer(hoja)
    assert frases["ventas"] == "Sus ventas de 2025" and frases["ganancia"] == "Ganó dinero en 2025"
    assert "valor" not in frases


def test_sin_costo_de_ventas_no_se_inventa(dos_anios, tmp_path):
    for d in dos_anios:
        d.estado("ER").filas = [f for f in d.estado("ER").filas if f.estandar != "Costo de ventas"]
        d.estado("ER").filas.append(fila("Otra", 1.0))
    ws = libro(dos_anios, tmp_path)[0].wb[GRAFICOS]
    nombres = [f[1].value for f in ws.iter_rows()]
    assert "Costos, gastos y otros" in nombres and "Producir lo que vende" not in nombres
