"""Cuentas estandarizadas en español.

Cada regla es: (estados donde aplica, patrón sobre la etiqueta original en
inglés, patrón opcional sobre la sección, cuenta estándar).  Gana la primera
regla que coincide.  Las etiquetas se comparan en minúsculas y sin signos
tipográficos, de modo que "Total net sales" (Apple) y "Total revenues" (Tesla)
terminan en la misma cuenta estándar: "Ingresos totales".
"""
from __future__ import annotations

import re
import unicodedata


def normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKC", texto or "")
    t = t.replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-")
    t = re.sub(r"\(\d\)|\[\d\]", " ", t)          # llamadas a notas: (1), [2]
    t = t.lower().strip().rstrip(":").strip()
    return re.sub(r"\s+", " ", t)


# Las tres cuentas que resumen el estado de flujos de efectivo, en su orden habitual
FLUJOS = (
    "Flujo de efectivo de actividades de operación",
    "Flujo de efectivo de actividades de inversión",
    "Flujo de efectivo de actividades de financiamiento",
)

_NO_CORR = r"non-?current|long-?term"

REGLAS = [
    # ------------------------------------------------------------ Estado de resultados
    (("ER",), r"^(total )?(net )?(revenues?|sales)(, net)?$|^total net (sales|revenues?)$|^net (sales|revenues?)$", r"", "Ingresos totales"),
    (("ER",), r"^(total )?operating revenues?$", r"", "Ingresos totales"),
    (("ER",), r"^total costs? of (sales|revenues?|goods sold)|^costs? of (sales|revenues?|goods sold)( and services)?$", r"", "Costo de ventas"),
    (("ER",), r"^gross (margin|profit)", r"", "Utilidad bruta"),
    (("ER",), r"^research(,| and) development|^research, development", r"", "Gastos de investigación y desarrollo"),
    (("ER",), r"^selling, general and administrative|^sales, general and administrative", r"", "Gastos de ventas, generales y administrativos"),
    (("ER",), r"^sales and marketing|^marketing and sales|^selling and marketing", r"", "Gastos de ventas y marketing"),
    (("ER",), r"^general and administrative", r"", "Gastos generales y administrativos"),
    (("ER",), r"^restructuring", r"", "Gastos de reestructuración y otros"),
    (("ER",), r"^total operating expenses|^total costs and expenses", r"", "Total gastos operativos"),
    (("ER",), r"^operating (income|loss|\(loss\) income|income \(loss\))|^(income|loss|income \(loss\)) from operations", r"", "Utilidad operativa"),
    (("ER",), r"^interest (and other )?income", r"", "Ingresos por intereses"),
    (("ER",), r"^interest expense|^interest and (debt expense|other financial charges)", r"", "Gastos por intereses"),
    (("ER",), r"^other (income|expense|\(expense\)|income/\(expense\)|\(expense\) income|income \(expense\))", r"", "Otros ingresos (gastos), neto"),
    (("ER",), r"^(income|loss|income \(loss\)) before (provision for |benefit from |\(?provision for\)? ?)?(\(benefit from\) )?income taxes|before income taxes$|^(income|loss|earnings)( \(loss\))? before taxes$", r"", "Utilidad antes de impuestos"),
    (("ER",), r"^(provision for|benefit from|\(benefit from\) provision for|provision for \(benefit from\)) (\(benefit from\) )?income taxes|^income tax(es)? (expense|provision|benefit)|^provision for (\(benefit from\) )?taxes|^income taxes$|^provision for/\(benefit from\) income taxes", r"", "Impuesto a la renta"),
    (("ER",), r"attributable to (non-?controlling|redeemable)", r"", "Utilidad neta atribuible a participaciones no controladoras"),
    (("ER",), r"^net (income|loss|income \(loss\)|\(loss\) income) attributable to", r"", "Utilidad neta atribuible a accionistas comunes"),
    (("ER", "ERI", "EFE"), r"^net (income|loss|income \(loss\)|\(loss\) income|earnings)$|^net income including non-?controlling", r"", "Utilidad neta"),
    (("ER",), r"dividends? (declared )?per (common )?share", r"", "Dividendos declarados por acción"),

    # ------------------------------------------------------------ Resultados integrales
    (("ERI",), r"^total other comprehensive (income|loss|income/\(loss\)|income \(loss\)|\(loss\) income)|^other comprehensive (income|loss|income/\(loss\)|income \(loss\)|\(loss\) income)(, net of tax)?$", r"", "Total otro resultado integral"),
    (("ERI",), r"comprehensive (income|loss|income \(loss\)) attributable to (non-?controlling|redeemable)", r"", "Resultado integral atribuible a participaciones no controladoras"),
    (("ERI",), r"^comprehensive (income|loss|income \(loss\)) attributable to", r"", "Resultado integral atribuible a accionistas comunes"),
    (("ERI",), r"^(total )?comprehensive (income|loss|income \(loss\))$", r"", "Resultado integral total"),
    (("ERI",), r"foreign currency translation", r"", "Diferencias de conversión de moneda extranjera"),

    # ------------------------------------------------------------ Situación financiera
    (("ESF",), r"^total current assets", r"", "Total activo corriente"),
    (("ESF",), r"^total non-?current assets", r"", "Total activo no corriente"),
    (("ESF",), r"^total assets", r"", "Total activo"),
    (("ESF",), r"^total current liabilities", r"", "Total pasivo corriente"),
    (("ESF",), r"^total non-?current liabilities", r"", "Total pasivo no corriente"),
    (("ESF",), r"^total liabilities and .*(equity|deficit)|^total liabilities, .*equity", r"", "Total pasivo y patrimonio"),
    (("ESF",), r"^total liabilities$", r"", "Total pasivo"),
    (("ESF",), r"^total (share|stock)holders'? ?(equity|deficit|\(deficit\) equity|equity \(deficit\))", r"", "Total patrimonio atribuible a accionistas"),
    (("ESF",), r"^total equity|^total (share|stock)holders'? equity and non-?controlling", r"", "Total patrimonio"),
    (("ESF",), r"^redeemable non-?controlling", r"", "Participaciones no controladoras redimibles"),
    (("ESF",), r"^non-?controlling interests?", r"", "Participaciones no controladoras"),
    (("ESF",), r"^cash and cash equivalents|^cash, cash equivalents", r"", "Efectivo y equivalentes de efectivo"),
    (("ESF",), r"^restricted cash", r"", "Efectivo restringido"),
    (("ESF",), r"^(marketable securities|investments)$", _NO_CORR, "Inversiones negociables no corrientes"),
    (("ESF",), r"^(long-?term|non-?current) (marketable securities|investments)", r"", "Inversiones negociables no corrientes"),
    (("ESF",), r"^(short-?term |current )?(marketable securities|investments)$", r"", "Inversiones negociables corrientes"),
    (("ESF",), r"^(accounts|trade) receivable", r"", "Cuentas por cobrar comerciales, neto"),
    (("ESF",), r"^vendor non-?trade receivables", r"", "Cuentas por cobrar no comerciales a proveedores"),
    (("ESF",), r"^inventor(y|ies)", r"", "Inventarios"),
    (("ESF",), r"^prepaid expenses and other current assets|^other current assets", r"", "Otros activos corrientes"),
    (("ESF",), r"^property, plant and equipment|^property and equipment", r"", "Propiedades, planta y equipo, neto"),
    (("ESF",), r"^operating lease right-of-use assets", r"", "Activos por derecho de uso (arrendamiento operativo)"),
    (("ESF",), r"^goodwill", r"", "Plusvalía (goodwill)"),
    (("ESF",), r"^(acquired )?intangible assets", r"", "Activos intangibles, neto"),
    (("ESF",), r"^deferred tax assets", r"", "Activos por impuestos diferidos"),
    (("ESF",), r"^other non-?current assets|^other assets", r"", "Otros activos no corrientes"),
    (("ESF",), r"^accounts payable", r"", "Cuentas por pagar comerciales"),
    (("ESF",), r"^accrued (liabilities|expenses)", r"", "Pasivos acumulados (devengados) y otros"),
    (("ESF",), r"^deferred revenue", _NO_CORR, "Ingresos diferidos no corrientes"),
    (("ESF",), r"^deferred revenue, net of current|^(long-?term|non-?current) deferred revenue", r"", "Ingresos diferidos no corrientes"),
    (("ESF",), r"^deferred revenue", r"", "Ingresos diferidos corrientes"),
    (("ESF",), r"^commercial paper", r"", "Papeles comerciales"),
    (("ESF",), r"^term debt$", _NO_CORR, "Deuda a largo plazo"),
    (("ESF",), r"^long-?term debt(?!.*due within)(?!,? current (maturities|portion))|^debt and finance leases, net of current", r"", "Deuda a largo plazo"),
    (("ESF",), r"^term debt$|^current (portion|maturities|installments) of (long-?term )?debt|^short-?term debt|^short-?term borrowings|^long-?term debt( due within|,? current (maturities|portion))", r"", "Deuda a corto plazo (porción corriente)"),
    (("ESF",), r"^other current liabilities", r"", "Otros pasivos corrientes"),
    (("ESF",), r"^other (non-?current|long-?term) liabilities", r"", "Otros pasivos no corrientes"),
    (("ESF",), r"^(retained earnings|accumulated deficit)", r"", "Resultados acumulados"),
    (("ESF",), r"^accumulated other comprehensive", r"", "Otro resultado integral acumulado"),
    (("ESF",), r"^additional paid-in capital", r"", "Prima de emisión (capital adicional pagado)"),
    (("ESF",), r"^common stock and additional paid-in capital", r"", "Capital social y prima de emisión"),
    (("ESF",), r"^common stock", r"", "Capital social (acciones comunes)"),
    (("ESF",), r"^preferred stock", r"", "Acciones preferentes"),
    (("ESF",), r"^treasury stock", r"", "Acciones en tesorería"),
    (("ESF",), r"^commitments and contingencies", r"", "Compromisos y contingencias"),

    # ------------------------------------------------------------ Flujos de efectivo
    (("EFE",), r"^(net )?cash (provided by|generated by|\(?used in\)?|from|flows? from|provided by \(used in\)|\(used in\) provided by|used in\)?/?generated by)?.*operating activities$", r"", "Flujo de efectivo de actividades de operación"),
    (("EFE",), r"^(net )?cash (provided by|generated by|\(?used in\)?|from|flows? from|provided by \(used in\)|\(used in\) provided by)?.*investing activities$", r"", "Flujo de efectivo de actividades de inversión"),
    (("EFE",), r"^(net )?cash (provided by|generated by|\(?used in\)?|from|flows? from|provided by \(used in\)|\(used in\) provided by)?.*financing activities$", r"", "Flujo de efectivo de actividades de financiamiento"),
    (("EFE",), r"^(?!.*continu(ing|ed) operations).*beginning (balances?|of (the )?(period|year))", r"", "Efectivo al inicio del período"),
    (("EFE",), r"^(?!.*continu(ing|ed) operations).*\bend(ing)? (balances?|of (the )?(period|year))", r"", "Efectivo al final del período"),
    (("EFE",), r"^(net )?(increase|decrease|change|\(decrease\)|increase/\(decrease\)|increase \(decrease\)|\(decrease\) increase|decrease/\(increase\)).* in cash", r"", "Aumento (disminución) neto de efectivo"),
    (("EFE",), r"^(effect|impact) of (foreign )?(currency )?exchange[- ]rates?|^(effect of )?foreign (currency|exchange)( rate)? (effect|changes?|translation)?.*\bon cash|^effect of (foreign )?currency.*\bon cash", r"", "Efecto de la variación del tipo de cambio"),
    (("EFE",), r"^depreciation", r"", "Depreciación y amortización"),
    (("EFE",), r"^(share|stock)-based compensation", r"", "Compensación basada en acciones"),
    (("EFE",), r"^deferred income tax", r"", "Impuesto a la renta diferido"),
    (("EFE",), r"^(payments for (the )?acquisition of|purchases of|payments for|additions to) property|^capital expenditures", r"", "Inversiones en propiedades, planta y equipo (CapEx)"),
    (("EFE",), r"^(payments for )?repurchases? of common stock|^common stock repurchased", r"", "Recompra de acciones"),
    (("EFE",), r"^payments for dividends|^payments? of dividends|^(cash )?dividends paid|^common stock cash dividends paid", r"", "Dividendos pagados"),
    (("EFE",), r"^cash paid for income taxes|^income taxes paid", r"", "Impuesto a la renta pagado"),
    (("EFE",), r"^cash paid for interest|^interest paid", r"", "Intereses pagados"),
]

_COMPILADAS = [
    (tipos, re.compile(pat), re.compile(sec) if sec else None, nombre)
    for tipos, pat, sec, nombre in REGLAS if nombre
]

# Etiquetas XBRL (us-gaap) que la SEC usa habitualmente para cada cuenta estándar.
# Sirven para detectar una DIFERENCIA: si la SEC publica ese dato para el mismo
# período y no coincide con lo extraído, se marca en rojo.
ETIQUETAS_XBRL = {
    "Ingresos totales": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"],
    "Costo de ventas": ["CostOfGoodsAndServicesSold", "CostOfRevenue"],
    "Utilidad bruta": ["GrossProfit"],
    "Utilidad operativa": ["OperatingIncomeLoss"],
    "Utilidad neta": ["NetIncomeLoss", "ProfitLoss"],
    "Total activo corriente": ["AssetsCurrent"],
    "Total activo": ["Assets"],
    "Total pasivo corriente": ["LiabilitiesCurrent"],
    "Total pasivo": ["Liabilities"],
    "Total patrimonio atribuible a accionistas": ["StockholdersEquity"],
    "Total pasivo y patrimonio": ["LiabilitiesAndStockholdersEquity"],
    "Flujo de efectivo de actividades de operación": ["NetCashProvidedByUsedInOperatingActivities"],
    "Flujo de efectivo de actividades de inversión": ["NetCashProvidedByUsedInInvestingActivities"],
    "Flujo de efectivo de actividades de financiamiento": ["NetCashProvidedByUsedInFinancingActivities"],
    "Utilidad por acción básica": ["EarningsPerShareBasic"],
    "Utilidad por acción diluida": ["EarningsPerShareDiluted"],
}

# Conceptos que dicen sin duda qué cuenta es, aunque el nombre de la partida sea ambiguo: «Long-term
# debt, current maturities» vence dentro del año
CONCEPTOS_INEQUIVOCOS = {
    "LongTermDebtCurrent": "Deuda a corto plazo (porción corriente)",
    "LongTermDebtNoncurrent": "Deuda a largo plazo",
}


def estandarizar(tipo: str, seccion: str, etiqueta: str, unidad: str = "monetario") -> str:
    """Devuelve la cuenta estándar en español, o '' si no hay regla."""
    et = normalizar(etiqueta)
    sec = normalizar(seccion)
    if tipo == "ER" and unidad in ("por_accion", "acciones"):
        if re.search(r"effect of|antidilutive|anti-dilutive|incremental", et):
            return ""                      # acciones que se añaden al diluir, no el total
        junto = f"{sec} {et}"
        diluida = "dilut" in junto
        basica = "basic" in junto
        if unidad == "por_accion":
            if "dividend" in junto:
                return "Dividendos declarados por acción"
            if diluida and not basica:
                return "Utilidad por acción diluida"
            if basica and not diluida:
                return "Utilidad por acción básica"
            return ""
        if diluida and not basica:
            return "Acciones promedio ponderadas diluidas"
        if basica and not diluida:
            return "Acciones promedio ponderadas básicas"
        return ""
    for tipos, pat, pat_sec, nombre in _COMPILADAS:
        if tipo not in tipos:
            continue
        if pat_sec is not None and not pat_sec.search(sec):
            continue
        if pat.search(et):
            return nombre
    return ""
