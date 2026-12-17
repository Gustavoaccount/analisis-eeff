"""Estructuras de datos compartidas por todo el programa."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

# Códigos de estado financiero -> nombre en español
ESTADOS = {
    "ER": "Estado de resultados",
    "ERI": "Estado de resultados integrales",
    "ESF": "Estado de situación financiera",
    "EFE": "Estado de flujos de efectivo",
}
ORDEN_ESTADOS = {tipo: n for n, tipo in enumerate(ESTADOS)}
# Los tres que todo informe debe traer (el de resultados integrales puede ir unido al de resultados)
ESTADOS_PRINCIPALES = ("ER", "ESF", "EFE")
CAMBIOS_PATRIMONIO = "Estado de cambios en el patrimonio"      # se detecta, pero no se extrae

ESTADO_SEC = "SEC (datos oficiales)"        # `Prueba.estado` de las comparaciones con la SEC

ESCALAS = {1: "unidades", 1_000: "miles", 1_000_000: "millones", 1_000_000_000: "miles de millones"}


@dataclass
class Periodo:
    """Una columna de un estado financiero."""
    fin: dt.date | None          # fecha de cierre
    meses: int | None            # 0 = saldo a una fecha; 3, 6, 9, 12 = duración

    @property
    def tipo(self) -> str:
        if self.meses == 0:
            return "Saldo"
        if self.meses == 12:
            return "Anual"
        if self.meses == 3:
            return "Trimestre"
        if self.meses in (6, 9):
            return f"Acumulado {self.meses}M"
        return "Sin determinar"

    @property
    def etiqueta(self) -> str:
        fecha = self.fin.strftime("%d/%m/%Y") if self.fin else "¿fecha?"
        if self.meses == 0:
            return f"Saldo al {fecha}"
        if self.meses:
            return f"{self.meses}M al {fecha}"
        return f"Período al {fecha}"

    def clave(self):
        return (self.fin, self.meses)


@dataclass
class Fila:
    """Una línea de un estado financiero."""
    etiqueta: str
    seccion: str = ""
    valores: list = field(default_factory=list)   # un float o None por columna
    es_seccion: bool = False                      # título de sección, sin valores
    es_total: bool = False
    nivel: int = 0                                # sangría
    unidad: str = "monetario"                     # monetario | por_accion | acciones
    pagina: int = 0                               # índice de página (base 0)
    caja: tuple = (0, 0, 0, 0)                    # x0, y0, x1, y1 en la página
    estandar: str = ""                            # cuenta estandarizada en español
    sec: list = field(default_factory=list)       # por columna: coincide | diferencia | no_disponible | ""
    etiqueta_xbrl: list = field(default_factory=list)  # por columna: nombre oficial del concepto
    valor_sec: dict = field(default_factory=dict)  # columna -> valor oficial, solo donde hay diferencia
    editadas: set = field(default_factory=set)    # columnas que el usuario corrigió a mano
    signo_sec: dict = field(default_factory=dict)  # columna -> valor original de la SEC, si se ajustó al impreso
    desglose: bool = False                        # línea de un desglose (por segmento, producto…)
    nota: str = ""                                # aclaración sobre el origen de la línea
    x0: float = 0.0                               # borde izquierdo de la etiqueta en el PDF (da la sangría)

    @property
    def editado(self) -> bool:
        return bool(self.editadas)

    def multiplicador(self, estado: EstadoFinanciero) -> float:
        if self.unidad == "por_accion":
            return 1
        if self.unidad == "acciones":
            return estado.escala_acciones
        return estado.escala

    def multiplicador_sec(self, estado: EstadoFinanciero) -> float:
        """Como `multiplicador`, pero tal como la empresa declaró la cifra a la SEC."""
        mult = self.multiplicador(estado)
        return mult / estado.correccion_acciones if self.unidad == "acciones" else mult

    def nombre_unidad(self, estado: EstadoFinanciero) -> str:
        """Unidad en texto.  El programa trabaja en dólares; si el informe usa otra moneda, se avisa."""
        if self.unidad == "por_accion":
            return "USD por acción"
        if self.unidad == "acciones":
            e = ESCALAS.get(estado.escala_acciones, str(estado.escala_acciones))
            return "Acciones" if estado.escala_acciones == 1 else f"Acciones ({e})"
        e = ESCALAS.get(estado.escala, str(estado.escala))
        return "USD" if estado.escala == 1 else f"USD {e}"


@dataclass
class EstadoFinanciero:
    tipo: str                        # ER, ERI, ESF, EFE
    titulo: str                      # título original
    texto_unidades: str = ""
    escala: int = 1
    escala_acciones: int = 1
    correccion_acciones: int = 1     # 1000 o 1000000 si la empresa no declaró que sus acciones van en miles o millones
    periodos: list = field(default_factory=list)
    filas: list = field(default_factory=list)
    paginas: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    url: str = ""                    # página del estado en sec.gov, si se descargó de allí
    moneda: str = "USD"              # moneda del informe, según su encabezado

    @property
    def nombre(self) -> str:
        return ESTADOS.get(self.tipo, self.tipo)

    def filas_datos(self):
        return [f for f in self.filas if not f.es_seccion]

    def buscar(self, estandar: str) -> Fila | None:
        """Primera fila con esa cuenta estándar."""
        for f in self.filas:
            if not f.es_seccion and f.estandar == estandar:
                return f
        return None


@dataclass
class Prueba:
    """Resultado de una verificación."""
    estado: str            # nombre del estado o "Entre estados"
    nombre: str
    periodo: str
    esperado: float | None
    obtenido: float | None
    resultado: str         # ok | revisar | error
    detalle: str = ""

    @property
    def diferencia(self):
        if self.esperado is None or self.obtenido is None:
            return None
        return round(self.obtenido - self.esperado, 4)


@dataclass
class Documento:
    ruta: str
    archivo: str
    empresa: str = ""
    ticker: str = ""
    formulario: str = ""             # 10-K | 10-Q
    fin_periodo: dt.date | None = None
    url_sec: str = ""
    cik: str = ""
    estados: list = field(default_factory=list)
    pruebas: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    no_incluidos: list = field(default_factory=list)   # estados detectados pero no extraídos
    no_leidos: list = field(default_factory=list)      # estados del informe que fallaron al descargarse o leerse
    fuente_sec: str = ""             # descripción de la fuente usada para verificar
    error: str = ""
    origen: str = "PDF"              # PDF | SEC (descarga directa de datos estructurados)
    copia_local: str = ""            # copia del informe original guardada en disco, si se pidió
    anio_fiscal: int | None = None
    periodo_fiscal: str = ""         # FY, Q1, Q2, Q3
    presentado: dt.date | None = None   # fecha en que el informe se presentó a la SEC
    en_proceso: bool = False         # se está leyendo o descargando (solo lo usa la ventana)

    @property
    def identificador(self) -> str:
        fecha = self.fin_periodo.strftime("%Y-%m-%d") if self.fin_periodo else "s-f"
        quien = self.ticker or (self.empresa[:10].strip() if self.empresa else "Empresa")
        return f"{quien} {self.formulario or 'Informe'} {fecha}"

    def estado(self, tipo: str) -> EstadoFinanciero | None:
        for e in self.estados:
            if e.tipo == tipo:
                return e
        return None

    def ordenar_estados(self):
        self.estados.sort(key=lambda e: ORDEN_ESTADOS.get(e.tipo, len(ORDEN_ESTADOS)))

    def estados_que_faltan(self) -> list:
        """Nombres de los estados principales que no se encontraron."""
        return [ESTADOS[t].lower() for t in ESTADOS_PRINCIPALES if self.estado(t) is None]

    def resumen_pruebas(self):
        """(correctas, por revisar, con error)"""
        ok = sum(1 for p in self.pruebas if p.resultado == "ok")
        rev = sum(1 for p in self.pruebas if p.resultado == "revisar")
        err = sum(1 for p in self.pruebas if p.resultado == "error")
        return ok, rev, err

    def resumen_sec(self):
        """(coinciden, diferencias, no disponibles, total de celdas)"""
        c = d = n = t = 0
        for e in self.estados:
            for f in e.filas_datos():
                for i, v in enumerate(f.valores):
                    if v is None:
                        continue
                    t += 1
                    s = f.sec[i] if i < len(f.sec) else ""
                    if s == "coincide":
                        c += 1
                    elif s == "diferencia":
                        d += 1
                    else:
                        n += 1
        return c, d, n, t

    def semaforo(self) -> str:
        """error | revisar | ok"""
        if self.error:
            return "error"
        _, rev, err = self.resumen_pruebas()
        _, dif, _, _ = self.resumen_sec()
        if err or dif:
            return "error"
        if rev or not self.estados:
            return "revisar"
        return "ok"
