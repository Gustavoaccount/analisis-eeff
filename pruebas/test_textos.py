import pytest

from extractor.estandar import estandarizar
from extractor.glosario import traducir
from extractor.textos import numero_de_texto, sin_caracteres_de_control, tipo_de_titulo


@pytest.mark.parametrize(("texto", "valor"), [
    ("1,234", 1234), ("$1,234.5", 1234.5), ("(321)", -321), ("$(1,234)", -1234), ("($1,234)", -1234), ("-5", -5),
    ("—", 0), ("$—", 0), ("12", 12), ("Net", None), ("2025,", None), ("1,23", None), ("", None),
])
def test_numero_de_texto(texto, valor):
    assert numero_de_texto(texto) == valor


@pytest.mark.parametrize(("titulo", "tipo"), [
    ("CONSOLIDATED STATEMENTS OF OPERATIONS", "ER"),
    ("Consolidated Statements of Comprehensive Income", "ERI"),
    ("Condensed Consolidated Balance Sheets (Unaudited)", "ESF"),
    ("Consolidated Statements of Financial Condition", "ESF"),
    ("Consolidated Statements of Cash Flows", "EFE"),
    ("Consolidated Statements of Stockholders' Equity", "PAT"),
    ("Management's Discussion", None),
])
def test_tipo_de_titulo(titulo, tipo):
    assert tipo_de_titulo(titulo) == tipo


def test_caracteres_de_control():
    assert sin_caracteres_de_control("Net\x02 sales\n") == "Net sales\n"


def test_nombres_distintos_llegan_a_la_misma_cuenta():
    assert estandarizar("ER", "", "Total net sales") == estandarizar("ER", "", "Total revenues") == "Ingresos totales"
    assert estandarizar("ER", "", "Provision for (benefit from) taxes") == "Impuesto a la renta"
    assert estandarizar("ESF", "", "Long-term debt due within one year") == "Deuda a corto plazo (porción corriente)"
    assert estandarizar("ER", "Weighted average shares", "Effect of dilutive securities", "acciones") == ""
    assert estandarizar("EFE", "", "Cash from continuing operations, beginning of year") == ""
    assert estandarizar("ER", "", "Something unusual") == ""


def test_el_glosario_distingue_el_estado():
    assert traducir("ESF", "Accounts receivable, net") == "Cuentas por cobrar comerciales, neto"
    assert traducir("EFE", "Accounts receivable") == "Variación de cuentas por cobrar"
