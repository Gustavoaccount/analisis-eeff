import datetime as dt

from conftest import documento, fila

from extractor.modelos import EstadoFinanciero, Periodo
from extractor.verificacion import comprobar_totales, verificar_documento

CIERRE = Periodo(dt.date(2025, 12, 31), 0)


def resultados(*filas, ncol=1, tipo="ESF", de_pdf=True):
    est = EstadoFinanciero(tipo, "x", periodos=[CIERRE] * ncol, filas=list(filas))
    return [p.resultado for p in comprobar_totales(est, de_pdf)]


def test_un_informe_coherente_sale_en_verde():
    doc = documento()
    verificar_documento(doc)
    assert doc.semaforo() == "ok", [p for p in doc.pruebas if p.resultado != "ok"]


def test_una_cifra_mal_leida_sale_en_rojo():
    doc = documento()
    doc.estado("ESF").buscar("Total activo").valores[0] = 51.5
    verificar_documento(doc)
    assert doc.semaforo() == "error"


def test_total_que_no_cuadra_en_una_columna():
    filas = fila("A", 10.0, 20.0), fila("B", 5.0, 5.0), fila("Total", 15.0, 99.0)
    assert resultados(*filas, ncol=2) == ["ok", "error"]
    assert resultados(*filas, ncol=2, de_pdf=False) == ["ok", "revisar"]


def test_un_subtotal_no_se_cuenta_dos_veces():
    assert resultados(fila("A", 10.0), fila("B", 5.0), fila("Total current", 15.0), fila("C", 7.0),
                      fila("Total", 22.0)) == ["ok", "ok"]


def test_las_lineas_less_se_restan():
    assert resultados(fila("Total income", 100.0), fila("Less: noncontrolling interests", 8.0),
                      fila("Total attributable", 92.0))[-1] == "ok"


def test_se_admite_el_redondeo_de_una_suma_larga():
    partidas = [fila(f"P{n}", 10.0, 10.0) for n in range(6)]
    assert resultados(*partidas, fila("Total", 60.0, 62.0), ncol=2) == ["ok", "ok"]
    assert resultados(*partidas, fila("Total", 60.0, 70.0), ncol=2) == ["ok", "error"]


def test_sugiere_la_partida_con_el_signo_cambiado():
    est = EstadoFinanciero("ESF", "x", periodos=[CIERRE] * 2, filas=[
        fila("A", 10.0, 10.0), fila("B", 0.0, 4.0), fila("Total", 10.0, 6.0)])
    assert "Cuadraría si «B» fuera -4" in comprobar_totales(est, de_pdf=False)[1].detalle


def test_impuesto_presentado_en_negativo():
    doc = documento()
    doc.estado("ER").buscar("Impuesto a la renta").valores[0] *= -1
    verificar_documento(doc)
    assert doc.semaforo() == "ok"


def test_avisa_si_el_informe_no_esta_en_dolares():
    doc = documento()
    doc.estados[0].moneda = "CAD"
    verificar_documento(doc)
    assert [p.nombre for p in doc.pruebas if p.resultado == "revisar"] == ["Moneda del informe"]


def test_avisa_si_falta_un_estado():
    doc = documento()
    doc.estados.pop()
    verificar_documento(doc)
    assert doc.semaforo() == "revisar"
