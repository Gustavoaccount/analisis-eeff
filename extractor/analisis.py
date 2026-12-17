"""Partidas clave para el análisis financiero anual de una empresa.

Cada empresa presenta sus cuentas a su manera.  Este módulo localiza, en las
partidas de sus 10-K, las magnitudes que necesitan los ratios (ventas, deuda,
patrimonio…) por su cuenta estándar o por su etiqueta oficial de la SEC, y dice
cómo calcular las que la empresa no presenta (la utilidad bruta, por ejemplo,
como ventas menos costo).

Aquí no se calcula ninguna cifra: las hojas de Excel (hojas_analisis.py) lo
hacen con fórmulas, para que todo se pueda seguir y modificar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from . import excel, series
from .modelos import Documento, EstadoFinanciero, Fila
from .series import Columna, Serie

ACCIONES, POR_ACCION = "acciones", "por_accion"
TASA_DUDOSA = 0.2                     # intereses ÷ deuda a partir de los cuales se avisa
DEUDA_EXCESIVA = 1.5                  # deuda ÷ capitalización a partir de la cual se avisa
# Conceptos propios de bancos, aseguradoras y financieras: en ellas la deuda es la materia prima del
# negocio, no hay activo corriente y el WACC, el ROIC y el EVA habituales no tienen sentido.
_CONCEPTOS_FINANCIEROS = {"InterestIncomeExpenseNet", "NoninterestIncome", "Deposits", "PremiumsEarnedNet",
                          "InterestAndDividendIncomeOperating", "LiabilityForFuturePolicyBenefits"}


@dataclass(frozen=True)
class Magnitud:
    """Una cifra clave y dónde encontrarla.

    `opciones` son grupos de nombres, del más al menos fiable: cuentas estándar o etiquetas XBRL.
    Cada año se usa el primer grupo del que la empresa presente algo, sumando todas sus partidas.
    `derivada` es (fórmula, explicación) si se puede calcular a partir de otras: los nombres entre
    llaves son las claves de esas magnitudes.
    """
    clave: str
    nombre: str
    estado: str                            # ER | ESF | EFE, o "" si siempre se calcula
    opciones: tuple = ()
    derivada: tuple | None = None
    aproximada: tuple | None = None        # como `derivada`, para cuando también falta algo de lo que usa
    unidad: str = "monetario"
    absoluto: bool = False                 # se toma sin signo: unas empresas presentan el gasto en negativo
    mayor: bool = False                    # si hay varias partidas, vale la mayor (el total) y no la suma


MAGNITUDES = (
    # ---- resultados
    Magnitud("ventas", "Ingresos totales", "ER",
             (("Ingresos totales", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
               "RevenueFromContractWithCustomerIncludingAssessedTax", "RegulatedAndUnregulatedOperatingRevenue",
               "SalesRevenueNet", "RevenuesNetOfInterestExpense"),), mayor=True),
    Magnitud("costo", "Costo de ventas", "ER",
             (("Costo de ventas",), ("CostOfRevenue",), ("CostOfGoodsAndServicesSold",)), absoluto=True, mayor=True),
    Magnitud("bruta", "Utilidad bruta", "ER", (("Utilidad bruta",), ("GrossProfit",)),
             ("{ventas}-{costo}", "Ingresos − Costo de ventas")),
    Magnitud("ebit", "Utilidad operativa (EBIT)", "ER", (("Utilidad operativa",), ("OperatingIncomeLoss",)),
             ("{antes_impuestos}+{intereses}", "Utilidad antes de impuestos + Intereses"),
             ("{antes_impuestos}", "Utilidad antes de impuestos (aproximación: la empresa no presenta sus intereses)")),
    Magnitud("intereses", "Gastos por intereses", "ER",
             (("Gastos por intereses",), ("InterestExpense", "InterestExpenseNonoperating", "FinancingInterestExpense",
                                          "InterestAndDebtExpense", "InterestAndOtherFinancialCharges"),
              ("InterestExpenseDebt", "FinanceLeaseAndFinancingObligationInterestExpense"),
              ("InterestExpenseOperating", "InterestExpenseNonOperating"),
              ("Intereses pagados",), ("InterestPaidNet",), ("InterestPaid",),
              ("InterestIncomeExpenseNonoperatingNet",)), absoluto=True),      # a falta de otra cosa, el neto
    Magnitud("antes_impuestos", "Utilidad antes de impuestos", "ER",
             (("Utilidad antes de impuestos",),
              ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",),
              ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethod"
               "Investments",))),
    Magnitud("impuesto", "Impuesto a la renta", "ER", (("Impuesto a la renta",), ("IncomeTaxExpenseBenefit",))),
    Magnitud("neta", "Utilidad neta", "ER", (("Utilidad neta",), ("ProfitLoss",), ("NetIncomeLoss",))),
    Magnitud("upa", "Utilidad por acción diluida", "ER",
             (("EarningsPerShareDiluted",), ("Utilidad por acción diluida",)), unidad=POR_ACCION),
    Magnitud("acciones", "Acciones promedio diluidas (millones)", "ER",
             (("Acciones promedio ponderadas diluidas",), ("WeightedAverageNumberOfDilutedSharesOutstanding",),
              ("Acciones promedio ponderadas básicas",), ("WeightedAverageNumberOfSharesOutstandingBasic",),
              ("WeightedAverageNumberOfShareOutstandingBasicAndDiluted",)),
             ("{neta}/{upa}", "Utilidad neta ÷ Utilidad por acción diluida"), unidad=ACCIONES, mayor=True),
    # ---- balance
    Magnitud("efectivo", "Efectivo y equivalentes", "ESF",
             (("Efectivo y equivalentes de efectivo",), ("CashAndCashEquivalentsAtCarryingValue",),
              ("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",))),
    Magnitud("inversiones", "Inversiones a corto plazo", "ESF",
             (("Inversiones negociables corrientes", "ShortTermInvestments", "MarketableSecuritiesCurrent",
               "AvailableForSaleSecuritiesDebtSecuritiesCurrent", "MarketableSecurities"),)),
    Magnitud("cobrar", "Cuentas por cobrar", "ESF",
             (("Cuentas por cobrar comerciales, neto",), ("AccountsReceivableNetCurrent",), ("ReceivablesNetCurrent",),
              ("AccountsNotesAndLoansReceivableNetCurrent",))),
    Magnitud("inventario", "Inventarios", "ESF", (("Inventarios",), ("InventoryNet",))),
    Magnitud("activo_corriente", "Activo corriente", "ESF", (("Total activo corriente",), ("AssetsCurrent",))),
    Magnitud("activo", "Activo total", "ESF", (("Total activo",), ("Assets",))),
    Magnitud("pagar", "Cuentas por pagar", "ESF",
             (("Cuentas por pagar comerciales",), ("AccountsPayableCurrent",), ("AccountsPayableTradeCurrent",),
              ("AccountsPayableAndAccruedLiabilitiesCurrent",))),
    Magnitud("pasivo_corriente", "Pasivo corriente", "ESF", (("Total pasivo corriente",), ("LiabilitiesCurrent",))),
    Magnitud("deuda_corta", "Deuda financiera a corto plazo", "ESF",
             (("DebtCurrent",),
              ("Deuda a corto plazo (porción corriente)", "Papeles comerciales", "ShortTermBorrowings",
               "OtherShortTermBorrowings", "ShortTermBankLoansAndNotesPayable", "CommercialPaper",
               "NotesAndLoansPayable", "NotesPayableCurrent", "LoansPayableCurrent", "LongTermDebtCurrent",
               "LongTermDebtAndCapitalLeaseObligationsCurrent", "ConvertibleNotesPayableCurrent",
               "ConvertibleDebtCurrent", "SecuredDebtCurrent", "UnsecuredDebtCurrent", "SeniorNotesCurrent",
               "LinesOfCreditCurrent", "OtherLoansPayableCurrent", "LongTermDebtAndFinanceLeasesCurrent",
               "FinanceLeaseLiabilityCurrent", "CapitalLeaseObligationsCurrent"))),
    Magnitud("deuda_larga", "Deuda financiera a largo plazo", "ESF",
             (("Deuda a largo plazo", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
               "LongTermNotesPayable", "ConvertibleLongTermNotesPayable", "SeniorLongTermNotes",
               "UnsecuredLongTermDebt", "OtherLongTermDebtNoncurrent", "LongTermLoansPayable",
               "LongTermNotesAndLoans", "LongTermDebtAndFinanceLeasesNoncurrent", "ConvertibleDebtNoncurrent",
               "SecuredLongTermDebt", "LongTermLineOfCredit", "LongTermCommercialPaperNoncurrent", "SecuredDebt",
               "UnsecuredDebt", "SeniorNotes", "NotesPayable", "LoansPayable", "LineOfCredit",
               "ConvertibleNotesPayable",
               "FinanceLeaseLiabilityNoncurrent", "CapitalLeaseObligationsNoncurrent"), ("LongTermDebt",))),
    Magnitud("deuda", "Deuda financiera total", "", (),
             ("SUM({deuda_corta},{deuda_larga})", "Deuda a corto + a largo plazo (sin arrendamientos operativos)")),
    Magnitud("patrimonio", "Patrimonio total", "ESF",
             (("Total patrimonio",), ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
              ("Total patrimonio atribuible a accionistas",), ("StockholdersEquity",))),
    Magnitud("pasivo", "Pasivo total", "", (),
             ("{activo}-{patrimonio}", "Activo − Patrimonio")),
    # ---- flujos
    Magnitud("depreciacion", "Depreciación y amortización", "EFE",
             (("Depreciación y amortización",), ("DepreciationDepletionAndAmortization",),
              ("DepreciationAndAmortization",), ("Depreciation",)), absoluto=True),
    Magnitud("operacion", "Flujo de operación", "EFE", (("Flujo de efectivo de actividades de operación",),)),
    Magnitud("capex", "Inversión en activo fijo (CapEx)", "EFE",
             (("Inversiones en propiedades, planta y equipo (CapEx)",),
              ("PaymentsToAcquirePropertyPlantAndEquipment",), ("PaymentsToAcquireProductiveAssets",),
              ("PaymentsToAcquireOtherPropertyPlantAndEquipment",)), absoluto=True, mayor=True),
    Magnitud("dividendos", "Dividendos pagados", "EFE",
             (("Dividendos pagados",), ("PaymentsOfDividends",), ("PaymentsOfDividendsCommonStock",),
              ("PaymentsOfOrdinaryDividends",)), absoluto=True, mayor=True),
    Magnitud("ebitda", "EBITDA", "", (), ("{ebit}+{depreciacion}", "EBIT + Depreciación y amortización")),
    Magnitud("libre", "Flujo de caja libre", "", (), ("{operacion}-{capex}", "Flujo de operación − CapEx")),
)
POR_CLAVE = {m.clave: m for m in MAGNITUDES}
# Magnitudes que una empresa puede no tener (Microsoft casi no tiene inventario, Tesla no paga
# dividendos): si faltan, valen cero y no impiden calcular lo demás.
OPCIONALES = {"inversiones", "inventario", "deuda_corta", "deuda_larga", "dividendos"}
_RE_DEUDA = re.compile(r"\b(debt|borrowings?|(notes?|loans?) payable|commercial paper|senior notes|credit facility|"
                       r"term loans?|convertible notes)\b", re.I)
_RE_NO_ES_DEUDA = re.compile(r"receivable|securities|investment|unamortized|reserve|issuance cost", re.I)


# Partidas que, si la empresa solo las presenta divididas (Caterpillar separa la deuda de su división
# industrial y la de su financiera), se suman para obtener el total
_SUMABLES = {t for clave in ("deuda_corta", "deuda_larga", "intereses") for g in POR_CLAVE[clave].opciones for t in g}


@dataclass
class Hallazgo:
    """De qué partidas sale una magnitud en un año: índices de columna de la serie."""
    magnitud: Magnitud
    partidas: list = field(default_factory=list)


@dataclass
class Empresa:
    """Una empresa y sus años fiscales, del más antiguo al más reciente."""
    serie: Serie
    hallazgos: dict                        # clave de magnitud -> [Hallazgo por año]
    documentos: dict                       # identificador -> Documento

    @property
    def clave(self) -> str:
        return self.serie.clave

    @property
    def anios(self) -> list:
        """Informes 10-K, uno por año."""
        return [f.informe for f in self.serie.anual]

    def valor(self, columna: int, anio: int) -> float | None:
        return self.serie.anual[anio].celdas[columna].valor

    def como_se_calcula(self, m: Magnitud, anio: int) -> tuple:
        """(fórmula, explicación) de una magnitud que la empresa no presenta ese año."""
        usadas = [c for c in POR_CLAVE if "{" + c + "}" in m.derivada[0] and c not in OPCIONALES]
        falta = any(not self.hallazgos[c][anio].partidas and not POR_CLAVE[c].derivada for c in usadas)
        return m.aproximada if m.aproximada and falta else m.derivada

    @property
    def es_financiera(self) -> bool:
        conceptos = {t for c in self.serie.columnas for t in c.etiquetas_xbrl}
        sin_corriente = all(not h.partidas for h in self.hallazgos["activo_corriente"])
        return sin_corriente and bool(conceptos & _CONCEPTOS_FINANCIEROS)


def _coincide(col: Columna, grupo: tuple) -> bool:
    return col.estandar in grupo or any(t in grupo for t in col.etiquetas_xbrl)


def _buscar(serie: Serie, magnitud: Magnitud, anio: int) -> Hallazgo:
    """Partidas de las que sale la magnitud en ese año; ninguna si la empresa no la presenta."""
    celdas = serie.anual[anio].celdas
    for grupo in magnitud.opciones:
        halladas = [k for k, c in enumerate(serie.columnas)
                    if c.unidad == magnitud.unidad and celdas[k].valor is not None and _coincide(c, grupo)
                    and (c.tipo == magnitud.estado or (magnitud.clave == "intereses" and c.tipo == "EFE"))]
        if halladas:
            if magnitud.mayor:
                halladas = [max(halladas, key=lambda k: abs(celdas[k].valor))]
            elif magnitud.clave not in ("deuda_corta", "deuda_larga", "inversiones", "intereses"):
                halladas = halladas[:1]
            return Hallazgo(magnitud, halladas)
    return Hallazgo(magnitud)


def _clase_principal(est: EstadoFinanciero, con_total: set) -> list:
    """Acciones y utilidad por acción de la clase con más acciones, si solo se presentan por clase.

    Visa las da para cada una de sus clases; las de la clase A ya suponen convertidas todas las demás.
    """
    acciones, upa = "WeightedAverageNumberOfDilutedSharesOutstanding", "EarningsPerShareDiluted"
    por_clase = [f for f in est.filas_datos() if f.desglose and acciones in f.etiqueta_xbrl and any(f.valores)]
    if not por_clase or acciones in con_total:
        return []
    mayor = max(por_clase, key=lambda f: max(v or 0 for v in f.valores))
    de_esa_clase = [f for f in est.filas_datos() if f.desglose and f.seccion == mayor.seccion
                    and upa in f.etiqueta_xbrl and upa not in con_total]
    return [replace(f, etiqueta=f"{f.etiqueta} ({f.seccion})", desglose=False) for f in (mayor, *de_esa_clase[:1])]


def _sumar_desgloses(est: EstadoFinanciero) -> EstadoFinanciero:
    """Copia del estado con un total para cada partida sumable que solo aparece desglosada."""
    con_total = {t for f in est.filas_datos() if not f.desglose for t in f.etiqueta_xbrl}
    grupos = {}
    for f in est.filas_datos():
        concepto = f.etiqueta_xbrl[0] if f.etiqueta_xbrl else ""
        if f.desglose and concepto in _SUMABLES - con_total:
            grupos.setdefault(concepto, []).append(f)
    totales = [Fila(filas[0].etiqueta + (" (suma de divisiones)" if len(filas) > 1 else ""), unidad="monetario",
                    valores=[sum(v for v in columna if v is not None) if any(v is not None for v in columna) else None
                             for columna in zip(*(f.valores for f in filas), strict=True)],
                    sec=[""] * len(est.periodos), etiqueta_xbrl=[concepto] * len(est.periodos))
               for concepto, filas in grupos.items()] + _clase_principal(est, con_total)
    return replace(est, filas=est.filas + totales) if totales else est


def _avisos_de_deuda(e: Empresa, n: int) -> list[str]:
    """Deuda que parece quedar fuera del total, y costos de la deuda que no son creíbles."""
    avisos, quien = [], f"{e.clave} {e.anios[n].anio}"
    usadas = {k for c in ("deuda_corta", "deuda_larga") for k in e.hallazgos[c][n].partidas}
    activo = e.hallazgos["activo"][n].partidas
    minimo = 0.01 * abs(e.valor(activo[0], n)) if activo else 0
    fuera = [c.titulo for k, c in enumerate(e.serie.columnas)
             if c.tipo == "ESF" and c.unidad == "monetario" and k not in usadas and (e.valor(k, n) or 0) > minimo
             and _RE_DEUDA.search(c.etiqueta) and not _RE_NO_ES_DEUDA.search(c.etiqueta)]
    if fuera:
        avisos.append(f"{quien}: «{'», «'.join(fuera)}» parece deuda y no está incluida en la deuda financiera. "
                      "Si lo es, súmala en la hoja Datos.")
    deuda = sum(e.valor(k, n) for k in usadas)
    intereses = sum(abs(e.valor(k, n)) for k in e.hallazgos["intereses"][n].partidas)
    if deuda > 0 and intereses / deuda > TASA_DUDOSA:
        avisos.append(f"{quien}: los intereses son el {intereses / deuda:.0%} de la deuda, una tasa poco creíble. "
                      "Revisa ambas partidas en la hoja Datos.")
    return avisos


def aviso_de_apalancamiento(e: Empresa, mercados: list) -> str:
    """Con mucha más deuda que valor en bolsa, la beta apalancada y el WACC dejan de ser razonables."""
    veces = {}
    for n, m in enumerate(mercados):
        neta, upa, acciones, *deuda = ([e.valor(k, n) for k in e.hallazgos[c][n].partidas]
                                       for c in ("neta", "upa", "acciones", "deuda_corta", "deuda_larga"))
        cuantas = acciones[0] if acciones else neta[0] / upa[0] if neta and upa and upa[0] else 0
        valor = cuantas * (m.precio.valor or 0) * (m.divisiones.valor or 1)
        if valor > 0 and sum(map(sum, deuda)) / valor > DEUDA_EXCESIVA:
            veces[e.anios[n].anio] = sum(map(sum, deuda)) / valor
    if not veces:
        return ""
    anio = max(veces)
    return (f"{e.clave}: en {anio} su deuda es {veces[anio]:.1f} veces su valor en bolsa, algo propio de las empresas "
            "que tienen una financiera dentro. Toma su beta, su WACC y su EVA con cautela.")


def avisos_de_datos(e: Empresa) -> list[str]:
    """Incoherencias entre partidas que delatan que alguna se tomó de la línea equivocada."""
    avisos = []
    for n in range(len(e.anios)):
        avisos += [] if e.es_financiera else _avisos_de_deuda(e, n)
    aproximados = [str(e.anios[n].anio) for n, h in enumerate(e.hallazgos["ebit"])
                   if not h.partidas and e.como_se_calcula(POR_CLAVE["ebit"], n) == POR_CLAVE["ebit"].aproximada]
    if aproximados and not e.es_financiera:
        avisos.append(f"{e.clave} {', '.join(aproximados)}: la empresa no presenta su utilidad operativa ni sus "
                      "intereses. Se usa la utilidad antes de impuestos como EBIT aproximado.")
    for n, inf in enumerate(e.anios):
        cifras = [e.hallazgos[c][n].partidas for c in ("neta", "acciones", "upa")]
        if not all(cifras):
            continue
        neta, acciones, upa = (e.valor(p[0], n) for p in cifras)
        # las participaciones no controladoras y las acciones preferentes explican diferencias pequeñas
        if acciones and abs(neta / acciones - upa) > max(0.5, 0.2 * abs(upa)):
            avisos.append(f"{e.clave} {inf.anio}: la utilidad neta entre el número de acciones da "
                          f"{neta / acciones:,.2f} y la empresa declara {upa:,.2f} por acción. Revisa ambas en la "
                          "hoja Datos.")
    return avisos


def preparar(docs: list[Documento]) -> list[Empresa]:
    """Empresas que tienen al menos un 10-K entre los documentos."""
    docs = [replace(d, estados=[_sumar_desgloses(e) for e in d.estados])
            for d in excel.sin_repetidos(docs) if d.formulario == "10-K"]
    if not docs:
        return []
    bd = excel.combinar([], [r for d in docs for r in excel.registros_de_documento(d)])
    empresas = []
    for serie in series.construir(bd, [excel.registro_de_documento(d) for d in docs]):
        hallazgos = {m.clave: [_buscar(serie, m, n) for n in range(len(serie.anual))] for m in MAGNITUDES}
        for corta, larga in zip(hallazgos["deuda_corta"], hallazgos["deuda_larga"], strict=True):
            larga.partidas = [k for k in larga.partidas if k not in corta.partidas]       # nunca dos veces
        empresas.append(Empresa(serie, hallazgos, {d.identificador: d for d in docs}))
    return empresas
