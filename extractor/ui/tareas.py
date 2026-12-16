"""Trabajo en segundo plano, para que la ventana no se congele mientras se lee o se descarga."""
from __future__ import annotations

import os

from PySide6.QtCore import QThread, Signal

from .. import edgar
from ..modelos import Documento
from ..pdf_extraccion import extraer_documento
from ..sec import verificar_con_sec
from ..verificacion import verificar_documento


class Tarea(QThread):
    """Ejecuta una función y avisa con `hecho` (su resultado) o `fallo` (la excepción)."""
    hecho = Signal(object)
    fallo = Signal(object)

    def __init__(self, funcion, *args, **opciones):
        super().__init__()
        self.funcion, self.args, self.opciones = funcion, args, opciones

    def run(self):
        try:
            resultado = self.funcion(*self.args, **self.opciones)
        except Exception as e:  # noqa: BLE001  (la ventana muestra el motivo)
            self.fallo.emit(e)
        else:
            self.hecho.emit(resultado)


class Procesador(QThread):
    """Descarga, lee y verifica informes uno a uno.  Emite `listo` con cada Documento terminado."""
    avance = Signal(str)
    listo = Signal(object)

    def __init__(self, usar_sec: bool, correo: str, rutas=(), informes=(), documentos=(), carpeta_copia: str = ""):
        super().__init__()
        self.usar_sec, self.correo, self.carpeta_copia = usar_sec, correo, carpeta_copia
        self.rutas = list(rutas)                # PDF por leer
        self.informes = list(informes)          # informes por descargar de la SEC
        self.documentos = list(documentos)      # documentos ya leídos que se verifican de nuevo

    @property
    def total(self) -> int:
        return len(self.rutas) + len(self.informes) + len(self.documentos)

    def run(self):
        trabajos = [(self._descargar, i) for i in self.informes] + [(self._leer, r) for r in self.rutas] + \
                   [(self._verificar, d) for d in self.documentos]
        for funcion, elemento in trabajos:
            if self.isInterruptionRequested():
                return
            self.listo.emit(funcion(elemento))

    def _descargar(self, informe: edgar.Informe) -> Documento:
        self.avance.emit(f"Descargando {informe.identificador} de la SEC…")
        try:
            return self._verificar(edgar.descargar_informe(informe, self.correo, self.carpeta_copia))
        except Exception as e:  # noqa: BLE001
            return Documento(ruta=informe.url, archivo=informe.identificador, origen="SEC",
                             error=f"Error inesperado: {e}")

    def _leer(self, ruta: str) -> Documento:
        nombre = os.path.basename(ruta)
        self.avance.emit(f"Leyendo {nombre}…")
        try:
            return self._verificar(extraer_documento(ruta))
        except Exception as e:  # noqa: BLE001
            return Documento(ruta=ruta, archivo=nombre, error=f"Error inesperado: {e}")

    def _verificar(self, doc: Documento) -> Documento:
        if doc.error:
            return doc
        try:
            verificar_documento(doc)
            if self.usar_sec:
                self.avance.emit(f"Comparando {doc.archivo} con los datos de la SEC…")
                verificar_con_sec(doc, self.correo)
        except Exception as e:  # noqa: BLE001  (los datos leídos siguen siendo útiles)
            doc.avisos.append(f"No se pudo verificar: {e}")
        return doc
