"""Calcula las fórmulas de los libros que genera el programa, para poder probarlas sin Excel.

Entiende solo lo que usan esas fórmulas: operaciones, comparaciones, referencias a celdas y las
funciones IF, IFERROR, COUNT, SUM, ABS, MAX, MIN, N, ISNUMBER, FIXED, INDEX y MATCH (exacto, en una columna).
"""
import operator
import re

_TOKEN = re.compile(r"""\s*(?:(?P<texto>"[^"]*")|(?P<celda>(?:'[^']+'!)?\$?[A-Z]{1,3}\$?\d+)"""
                    r"""|(?P<numero>\d+(?:\.\d+)?)|(?P<funcion>[A-Z]+)(?=\()|(?P<signo><=|>=|<>|[-+*/^(),<>=:&]))""")
_OPERACIONES = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv, "^": operator.pow,
                "=": operator.eq, "<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge,
                "&": lambda a, b: _texto(a) + _texto(b)}
_PRECEDENCIA = (("=", "<", ">", "<=", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",))


def _texto(v) -> str:
    return "" if v is None else f"{v:g}" if isinstance(v, (int, float)) else str(v)


class Libro:
    """Valores de un libro de openpyxl, calculando sus fórmulas."""

    def __init__(self, wb):
        self.wb, self.cache = wb, {}

    def valor(self, hoja: str, celda: str):
        clave = (hoja, celda)
        if clave not in self.cache:
            v = self.wb[hoja][celda].value
            self.cache[clave] = _Formula(self, hoja, v[1:]).calcular() if isinstance(v, str) and v[:1] == "=" else v
        return self.cache[clave]

    def fila(self, hoja: str, concepto: str, repeticion: int = 0) -> list:
        """Valores por año de la fila que empieza por `concepto`."""
        ws = self.wb[hoja]
        n = [f[0].row for f in ws.iter_rows(min_row=6) if f[0].value == concepto][repeticion]
        titulos = [c.column_letter for c in ws[5] if str(c.value).startswith("AF ")]
        return [self.valor(hoja, f"{letra}{n}") for letra in titulos]


class _Formula:
    def __init__(self, libro: Libro, hoja: str, texto: str):
        self.libro, self.hoja, self.tokens, i = libro, hoja, [], 0
        while i < len(texto):
            m = _TOKEN.match(texto, i)
            assert m, f"no se entiende la fórmula en «{texto[i:]}»"
            self.tokens.append((m.lastgroup, m.group(m.lastgroup)))
            i = m.end()
        self.i = 0

    def calcular(self):
        resultado = self._expresion(0)
        assert self.i == len(self.tokens), "sobran símbolos en la fórmula"
        return resultado()

    def _ver(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def _tomar(self, esperado=None):
        token = self._ver()
        assert esperado is None or token[1] == esperado, f"se esperaba {esperado} y hay {token[1]}"
        self.i += 1
        return token

    def _expresion(self, nivel):
        """Devuelve una función sin argumentos: así IF e IFERROR solo evalúan lo que hace falta."""
        if nivel == len(_PRECEDENCIA):
            return self._termino()
        izquierda = self._expresion(nivel + 1)
        while self._ver()[0] == "signo" and self._ver()[1] in _PRECEDENCIA[nivel]:
            operacion = _OPERACIONES[self._tomar()[1]]
            izquierda = self._combinar(operacion, izquierda, self._expresion(nivel + 1))
        return izquierda

    @staticmethod
    def _combinar(operacion, a, b):
        def evaluar():
            x, y = a(), b()
            if operacion is not operator.eq:
                x, y = 0 if x is None else x, 0 if y is None else y       # para Excel, una celda vacía vale cero
            return operacion(x, y)
        return evaluar

    def _termino(self):
        clase, texto = self._tomar()
        if texto == "-":
            termino = self._termino()
            return lambda: -termino()
        if texto == "(":
            dentro = self._expresion(0)
            self._tomar(")")
            return dentro
        if clase == "numero":
            return lambda: float(texto)
        if clase == "texto":
            return lambda: texto[1:-1]
        if clase == "celda":
            hoja, _, celda = texto.replace("$", "").rpartition("!")
            hoja = hoja.strip("'") or self.hoja
            if self._ver()[1] == ":":
                self._tomar()
                fin = self._tomar()[1].replace("$", "")
                return lambda: [self.libro.valor(hoja, c.coordinate) for f in self.libro.wb[hoja][f"{celda}:{fin}"]
                                for c in f]
            return lambda: self.libro.valor(hoja, celda)
        assert clase == "funcion", f"símbolo inesperado: {texto}"
        argumentos = []
        self._tomar("(")
        while self._ver()[1] != ")":
            argumentos.append(self._expresion(0))
            if self._ver()[1] == ",":
                self._tomar()
        self._tomar(")")
        return lambda: self._funcion(texto, argumentos)

    @staticmethod
    def _funcion(nombre, argumentos):
        if nombre == "IF":
            return argumentos[1 if argumentos[0]() else 2]()
        if nombre == "IFERROR":
            try:
                return argumentos[0]()
            except (ZeroDivisionError, TypeError, ValueError):
                return argumentos[1]()
        if nombre == "ISNUMBER":
            return isinstance(argumentos[0](), (int, float))
        if nombre == "N":
            v = argumentos[0]()
            return v if isinstance(v, (int, float)) else 0
        if nombre == "FIXED":
            return f"{argumentos[0]():,.{int(argumentos[1]())}f}"
        if nombre == "MATCH":
            return argumentos[1]().index(argumentos[0]()) + 1
        if nombre == "INDEX":
            return argumentos[0]()[argumentos[1]() - 1]
        numeros = [v for v in (a() for a in argumentos) if isinstance(v, (int, float))]
        return {"COUNT": len, "SUM": sum, "ABS": lambda n: abs(n[0]), "MAX": max, "MIN": min}[nombre](numeros)
