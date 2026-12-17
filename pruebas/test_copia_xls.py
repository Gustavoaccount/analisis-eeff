import struct

import pytest
import xlrd
from betas_ejemplo import archivo
from openpyxl import Workbook, load_workbook

from extractor import copia_xls


@pytest.fixture
def copia(tmp_path):
    """El archivo de ejemplo copiado, guardado y vuelto a abrir."""
    contenido = archivo(2025, {"Semiconductor": 1.5})
    libro = xlrd.open_workbook(file_contents=contenido, formatting_info=True)
    formulas, wb = copia_xls.leer_formulas(contenido, libro), Workbook()
    for n, nombre in enumerate(libro.sheet_names()):
        copia_xls.copiar_hoja(libro, n, wb.create_sheet(nombre), formulas)
    wb.save(tmp_path / "c.xlsx")
    return load_workbook(tmp_path / "c.xlsx", rich_text=True)


def test_conserva_las_formulas(copia):
    ws = copia["Industry Averages"]
    assert ws["F5"].value == '=IF($F$2="Effective",C5/(1+(1-E5)*D5),C5/(1+(1-$F$3)*D5))'
    assert ws["H5"].value == "=F5/(1-G5)"
    assert ws["I5"].value == "=AVERAGE(C5:$D5)"


def test_conserva_el_formato(copia):
    ws = copia["Industry Averages"]
    assert (ws["B1"].font.name, ws["B1"].font.italic, ws["B1"].number_format.lower()) == ("Verdana", True, "d-mmm-yy")
    assert [str(r) for r in ws.merged_cells.ranges] == ["B1:D1"]
    assert (ws["F2"].fill.fill_type, ws["F2"].fill.start_color.rgb) == ("solid", "00FFFF00")
    assert (ws["F2"].border.left.style, ws["F2"].border.right.style) == ("thick", None)
    assert ws["F3"].number_format == "0.00%"
    assert ws.column_dimensions["A"].width == 40
    tramos = copia["Explanations & FAQ"]["A1"].value
    assert str(tramos) == "Beta sin deuda" and tramos[-1].font.b


def ref(fila, columna):
    return struct.pack("<HH", fila, columna)


@pytest.mark.parametrize("codigo, origen, texto", [
    (b"\x1e\x02\x00\x1e\x03\x00\x03\x15\x1f" + struct.pack("<d", 0.5) + b"\x05", None, "(2+3)*0.5"),
    (b"\x17\x03\x00a\"b", None, '"a""b"'),
    (b"\x44" + ref(4, 0xC002) + b"\x13", None, "-C5"),
    (b"\x24" + ref(4, 0x0002), None, "$C$5"),
    # fórmula compartida: «la celda de la izquierda» y «la columna C de esta fila», vistas desde F11
    (b"\x4c" + ref(0, 0xC0FF) + b"\x4c" + ref(0, 0x8002) + b"\x06", (10, 5), "E11/$C11"),
    (b"\x25" + struct.pack("<HHHH", 0, 2, 0xC000, 0xC001) + b"\x19\x10\x00\x00", None, "SUM(A1:B3)"),
])
def test_traducir(codigo, origen, texto):
    assert copia_xls._traducir(None, codigo, 0, origen) == texto


@pytest.mark.parametrize("codigo", [b"", b"\x03", b"\x23\x01\x00\x00\x00", b"\x42\x01\xff\x00"])
def test_lo_que_no_se_sabe_traducir_no_se_inventa(codigo):
    with pytest.raises(copia_xls._NoTraducible):
        copia_xls._traducir(None, codigo, 0, None)
