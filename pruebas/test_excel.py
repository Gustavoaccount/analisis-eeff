import datetime as dt

import pytest
from conftest import documento
from openpyxl import load_workbook

from extractor import excel, hojas, precios, resumen


def leer(ws, cab=1):
    """Filas de una tabla como diccionarios."""
    titulos, *filas = ws.iter_rows(min_row=cab, values_only=True)
    return [dict(zip(titulos, f, strict=True)) for f in filas]


def test_el_cuarto_trimestre_es_el_anio_menos_nueve_meses(anio_completo, tmp_path):
    wb = load_workbook(excel.exportar(anio_completo, str(tmp_path / "a.xlsx")))
    serie = leer(wb["ACME Trimestral"], cab=6)
    assert [(f["Informe"], f["Trimestre"]) for f in serie] == [
        ("10-Q 2025", "Q1"), ("10-Q 2025", "Q2"), ("10-Q 2025", "Q3"), ("10-K 2025", "Q4")]
    assert [f["Net sales"] for f in serie] == [25, 25, 25, 25]
    assert [f["Inventories"] for f in serie] == [20, 20, 20, 20]                # el balance no se resta
    assert serie[3]["Cifras calculadas"].startswith("Resultados: 12M − 9M")
    assert leer(wb["ACME Anual"], cab=6)[0]["Net sales"] == 100
    assert wb["ACME Indicadores"]["D6"].value.startswith("=IF(OR('ACME Anual'!")


def test_el_maestro_por_partes_equivale_a_exportar_todo(anio_completo, tmp_path):
    todo = load_workbook(excel.exportar(anio_completo, str(tmp_path / "todo.xlsx")))
    ruta = str(tmp_path / "partes.xlsx")
    for parte in (anio_completo[2:], anio_completo[:2], anio_completo[1:3]):
        excel.exportar(parte, ruta, maestro=True)
    partes = load_workbook(ruta)
    for hoja in ("ACME Trimestral", "ACME Anual", "ACME Indicadores", "Diccionario"):
        assert list(todo[hoja].values) == list(partes[hoja].values)
    assert len(list(partes["Base de datos"].values)) == len(list(todo["Base de datos"].values))


def test_el_maestro_respeta_las_hojas_del_usuario(anio_completo, tmp_path):
    ruta = str(tmp_path / "m.xlsx")
    excel.exportar(anio_completo[:2], ruta, maestro=True)
    wb = load_workbook(ruta)
    wb.create_sheet("Mi resumen Anual")["A1"] = "mis notas"
    wb.save(ruta)
    excel.exportar(anio_completo[2:], ruta, maestro=True)
    assert load_workbook(ruta)["Mi resumen Anual"]["A1"].value == "mis notas"


def test_un_informe_cargado_dos_veces_se_exporta_una(tmp_path):
    doc, repetido = documento(), documento(origen="SEC", ruta="https://www.sec.gov/x.htm")
    wb = load_workbook(excel.exportar([doc, repetido], str(tmp_path / "a.xlsx")))
    assert len(leer(wb["Documentos"])) == 1
    assert len(leer(wb["Base de datos"])) == sum(len(e.filas_datos()) for e in doc.estados)


def test_un_nombre_que_parece_formula_se_escribe_como_texto(tmp_path):
    doc = documento()
    doc.estados[0].filas[0].etiqueta = '=HYPERLINK("https://example.com")'
    wb = load_workbook(excel.exportar([doc], str(tmp_path / "a.xlsx")))
    assert all(c.data_type != "f" for hoja in ("Base de datos", "ACME 10-K 2025-12-31 ER", "ACME Trimestral")
               for f in wb[hoja].iter_rows() for c in f)


def test_si_falla_el_guardado_el_libro_anterior_queda_intacto(tmp_path, monkeypatch):
    ruta = tmp_path / "a.xlsx"
    excel.exportar([documento()], str(ruta))
    antes = ruta.read_bytes()

    def falla(*_):
        raise OSError("disco lleno")
    monkeypatch.setattr(excel.Workbook, "save", falla)
    with pytest.raises(OSError, match="disco lleno"):
        excel.exportar([documento(ventas=200.0)], str(ruta))
    assert ruta.read_bytes() == antes
    assert [p.name for p in tmp_path.iterdir()] == ["a.xlsx"]


def test_nombres_de_hoja_validos_y_distintos():
    largo = "Empresa SA 10-K 2025-12-31 enmendado"
    nombres = {hojas.nombre_de_hoja(largo, t) for t in ("ER", "ERI", "ESF", "EFE")}
    assert len(nombres) == 4 and all(len(n) <= 31 for n in nombres)
    assert hojas.nombre_de_hoja("A/B:C", "ER") == "A-B-C ER"


def test_reporte_resumen(anio_completo, tmp_path, monkeypatch):
    for d in anio_completo:
        d.presentado = d.fin_periodo + dt.timedelta(days=30)
    monkeypatch.setattr(precios, "historial", lambda *_: [(dt.date(2025, 3, 28), 10.0), (dt.date(2025, 4, 30), 11.0)])
    claves = ["ER|Ingresos totales", "ESF|Inventarios"]
    ruta, avisos = resumen.exportar(anio_completo, str(tmp_path / "r.xlsx"),
                                    [d.identificador for d in anio_completo], claves)
    wb = load_workbook(ruta)
    filas = leer(wb["ACME Resumen"], cab=7)
    assert avisos == []
    assert [f["Net sales"] for f in filas] == [25, 50, 75, 100]               # tal como los reporta cada informe
    assert [f["Meses de resultados"] for f in filas] == [3, 6, 9, 12]
    assert (filas[0][resumen.T_CIERRE], filas[0][resumen.T_PRESENTACION]) == (10.0, 11.0)
    assert filas[3][resumen.T_CIERRE] is None
    assert len(wb["ACME Gráficos"]._charts) == 4


def test_el_resumen_se_genera_aunque_fallen_los_precios(anio_completo, tmp_path, monkeypatch):
    def falla(*_):
        raise RuntimeError("servicio caído")
    monkeypatch.setattr(precios, "historial", falla)
    _, avisos = resumen.exportar(anio_completo, str(tmp_path / "r.xlsx"), [anio_completo[0].identificador],
                                 ["ER|Ingresos totales"])
    assert any("servicio caído" in a for a in avisos)


def test_precio_en_dia_sin_mercado():
    serie = [(dt.date(2025, 3, 28), 10.0)]                                     # viernes
    assert precios.precio_en(serie, dt.date(2025, 3, 30)) == (10.0, dt.date(2025, 3, 28))
    assert precios.precio_en(serie, dt.date(2025, 4, 30)) == (None, None)
