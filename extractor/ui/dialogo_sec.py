"""Diálogo para buscar una empresa en la SEC y elegir qué informes descargar."""
from __future__ import annotations

import os
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .. import edgar
from ..config import ajustes, correo
from .estilo import COLORES, etiqueta
from .tareas import Tarea


class DialogoSEC(QDialog):
    """Buscar una empresa en la SEC y elegir qué informes descargar."""

    def __init__(self, padre):
        super().__init__(padre)
        self.setWindowTitle("Buscar informes en la SEC")
        self.resize(880, 640)
        self.correo = correo()
        self.empresas, self.informes = [], []
        self.seleccion, self.carpeta_copia = [], ""     # resultado del diálogo
        self._consulta: Tarea | None = None             # consulta en curso (solo una a la vez)
        self._hilos = []
        self._cambiando = False                         # True mientras se rellenan las listas: se ignoran sus señales
        v = QVBoxLayout(self)
        self._poner_busqueda(v)
        self._poner_informes(v)
        self._poner_copia(v)
        self._poner_pie(v)

    def _poner_busqueda(self, v: QVBoxLayout):
        v.addWidget(etiqueta("Empresa", "titulo"))
        self.txt = QLineEdit()
        self.txt.setPlaceholderText("Ticker o nombre: AAPL, Tesla, Coca Cola…")
        self.txt.returnPressed.connect(self.buscar)
        self.b_buscar = QPushButton("Buscar")
        self.b_buscar.clicked.connect(self.buscar)
        fila = QHBoxLayout()
        fila.addWidget(self.txt, 1)
        fila.addWidget(self.b_buscar)
        v.addLayout(fila)
        self.combo = QComboBox()
        self.combo.setVisible(False)
        self.combo.activated.connect(self.cargar_informes)
        v.addWidget(self.combo)

    def _poner_informes(self, v: QVBoxLayout):
        filtros = QVBoxLayout()
        filtros.addWidget(etiqueta("Años fiscales", "sub"))
        self.lista_anios = QListWidget()
        self.lista_anios.setFixedWidth(176)
        self.lista_anios.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lista_anios.itemChanged.connect(self._filtros_cambiados)
        filtros.addWidget(self.lista_anios, 1)
        filtros.addWidget(etiqueta("Tipo de informe", "sub"))
        self.chk_k = QCheckBox("10-K (anual)")
        self.chk_q = QCheckBox("10-Q (trimestral)")
        for c in (self.chk_k, self.chk_q):
            c.setChecked(True)
            c.toggled.connect(self._filtros_cambiados)
            filtros.addWidget(c)
        self.tabla = QTableWidget(0, 5)
        self.tabla.setHorizontalHeaderLabels(["Año fiscal", "Período", "Formulario", "Cierre del período",
                                              "Presentado a la SEC"])
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.verticalHeader().setDefaultSectionSize(26)
        self.tabla.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabla.setSelectionMode(QAbstractItemView.NoSelection)
        self.tabla.horizontalHeader().setStretchLastSection(True)
        for j, ancho in enumerate((120, 90, 110, 160)):
            self.tabla.setColumnWidth(j, ancho)
        self.tabla.itemChanged.connect(self._contar)
        cuerpo = QHBoxLayout()
        cuerpo.addLayout(filtros)
        cuerpo.addWidget(self.tabla, 1)
        v.addLayout(cuerpo, 1)

    def _poner_copia(self, v: QVBoxLayout):
        s = ajustes()
        documentos = s.value("carpeta_pdf", os.path.expanduser("~/Documents"), type=str)
        self.chk_copia = QCheckBox("Guardar también una copia del informe original (.htm) en:")
        self.chk_copia.setChecked(s.value("guardar_copia", False, type=bool))
        v.addWidget(self.chk_copia)
        self.txt_carpeta = QLineEdit(s.value("carpeta_copia", os.path.join(documentos, "Informes SEC"), type=str))
        self.b_carpeta = QPushButton("Elegir…")
        self.b_carpeta.clicked.connect(self._elegir_carpeta)
        fila = QHBoxLayout()
        fila.addWidget(self.txt_carpeta, 1)
        fila.addWidget(self.b_carpeta)
        v.addLayout(fila)
        self.chk_copia.toggled.connect(self._ver_carpeta)
        self._ver_carpeta()

    def _poner_pie(self, v: QVBoxLayout):
        self.l_estado = etiqueta("Escribe el ticker o el nombre de la empresa y pulsa Buscar.", "sub")
        b_cerrar = QPushButton("Cerrar")
        b_cerrar.clicked.connect(self.reject)
        self.b_descargar = QPushButton("Descargar")
        self.b_descargar.setMinimumWidth(200)
        self.b_descargar.setEnabled(False)
        self.b_descargar.clicked.connect(self.aceptar)
        pie = QHBoxLayout()
        pie.addWidget(self.l_estado, 1)
        pie.addWidget(b_cerrar)
        pie.addWidget(self.b_descargar)
        v.addLayout(pie)
        self.b_buscar.setDefault(True)

    # ---- utilidades
    def _ver_carpeta(self):
        self.txt_carpeta.setEnabled(self.chk_copia.isChecked())
        self.b_carpeta.setEnabled(self.chk_copia.isChecked())

    def _elegir_carpeta(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta para las copias", self.txt_carpeta.text())
        if d:
            self.txt_carpeta.setText(d)

    def _consultar(self, funcion, argumento, al_terminar):
        """Consulta la SEC en segundo plano; al terminar llama a `al_terminar` con el resultado."""
        tarea = Tarea(funcion, argumento, self.correo)

        def terminar(continuar, resultado):
            self._consulta = None            # ya se puede lanzar la siguiente, incluso desde `continuar`
            self.b_buscar.setEnabled(True)
            continuar(resultado)
        tarea.hecho.connect(partial(terminar, al_terminar))
        tarea.fallo.connect(partial(terminar, self._error))
        tarea.finished.connect(lambda: self._hilos.remove(tarea))
        self._consulta = tarea
        self._hilos.append(tarea)            # un QThread no debe destruirse antes de terminar
        self.b_buscar.setEnabled(False)
        tarea.start()

    def _error(self, error):
        self.l_estado.setText(f"<span style='color:{COLORES['error']}'>No se pudo consultar la SEC: {error}</span>")

    # ---- búsqueda
    def buscar(self):
        texto = self.txt.text().strip()
        if not texto or self._consulta:
            return
        self.l_estado.setText("Buscando en la SEC…")
        self._consultar(edgar.buscar_empresas, texto, self._empresas_listas)

    def _empresas_listas(self, empresas):
        self.empresas = empresas
        self.combo.clear()
        self.tabla.setRowCount(0)
        self.lista_anios.clear()
        self.informes = []
        self._contar()
        if not empresas:
            self.combo.setVisible(False)
            self.l_estado.setText("No se encontró ninguna empresa con ese ticker o nombre.")
            return
        for e in empresas:
            self.combo.addItem(e.texto)
        self.combo.setVisible(len(empresas) > 1)
        if len(empresas) > 1:
            self.l_estado.setText(f"Hay {len(empresas)} empresas que coinciden. Se muestra la primera; "
                                  "elige otra en la lista si no es la que buscas.")
        self.cargar_informes(0)

    def cargar_informes(self, i):
        if not (0 <= i < len(self.empresas)) or self._consulta:
            return
        e = self.empresas[i]
        if len(self.empresas) == 1:
            self.l_estado.setText(f"Consultando los informes de {e.texto}…")
        self._consultar(edgar.listar_informes, e, self._informes_listos)

    def _informes_listos(self, informes):
        self.informes = informes
        self._cambiando = True
        self.lista_anios.clear()
        for anio in sorted({i.anio_fiscal for i in informes}, reverse=True):
            it = QListWidgetItem(f"Año fiscal {anio}")
            it.setData(Qt.UserRole, anio)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.lista_anios.addItem(it)
        self.tabla.setRowCount(len(informes))
        nombres = {"FY": "Año completo", "Q1": "1.er trimestre", "Q2": "2.º trimestre", "Q3": "3.er trimestre"}
        for r, inf in enumerate(informes):
            celdas = [str(inf.anio_fiscal), nombres.get(inf.periodo_fiscal, inf.periodo_fiscal), inf.formulario,
                      inf.fin.strftime("%d/%m/%Y"), inf.presentado.strftime("%d/%m/%Y")]
            for c, texto in enumerate(celdas):
                it = QTableWidgetItem(texto)
                if inf.declarado:
                    it.setToolTip(f"En los datos de la SEC la empresa lo rotuló como {inf.declarado}; "
                                  "aquí se ordena por las fechas de cierre.")
                if c == 0:
                    it.setFlags((it.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
                    it.setCheckState(Qt.Unchecked)
                self.tabla.setItem(r, c, it)
        self._cambiando = False
        if informes:
            e = informes[0].empresa
            corregidos = sum(1 for i in informes if i.declarado)
            aviso = (f" En {corregidos} informe(s) el año fiscal rotulado por la empresa no coincidía con las "
                     "fechas y se corrigió." if corregidos else "")
            self.l_estado.setText(f"{e.texto}: {len(informes)} informes con datos estructurados. Marca los años "
                                  "fiscales a la izquierda o informes sueltos en la tabla." + aviso)
        else:
            self.l_estado.setText("Esta empresa no tiene informes 10-K o 10-Q con datos estructurados.")
        self._contar()

    def _filtros_cambiados(self, *_):
        if self._cambiando:
            return
        anios = {self.lista_anios.item(i).data(Qt.UserRole) for i in range(self.lista_anios.count())
                 if self.lista_anios.item(i).checkState() == Qt.Checked}
        tipos = {t for t, c in (("10-K", self.chk_k), ("10-Q", self.chk_q)) if c.isChecked()}
        self._cambiando = True
        for r, inf in enumerate(self.informes):
            marcado = inf.anio_fiscal in anios and inf.formulario in tipos
            self.tabla.item(r, 0).setCheckState(Qt.Checked if marcado else Qt.Unchecked)
        self._cambiando = False
        self._contar()

    def _marcados(self):
        return [inf for r, inf in enumerate(self.informes)
                if self.tabla.item(r, 0) is not None and self.tabla.item(r, 0).checkState() == Qt.Checked]

    def _contar(self, *_):
        if self._cambiando:
            return
        n = len(self._marcados())
        self.b_descargar.setEnabled(n > 0)
        self.b_descargar.setText(f"Descargar {n} informe(s)" if n else "Descargar")
        self.b_descargar.setDefault(n > 0)

    def aceptar(self):
        self.seleccion = self._marcados()
        if not self.seleccion:
            return
        s = ajustes()
        s.setValue("guardar_copia", self.chk_copia.isChecked())
        self.carpeta_copia = ""
        if self.chk_copia.isChecked():
            carpeta = self.txt_carpeta.text().strip()
            if not carpeta:
                QMessageBox.warning(self, "Copia del informe", "Elige la carpeta donde guardar las copias.")
                return
            s.setValue("carpeta_copia", carpeta)
            self.carpeta_copia = carpeta
        self.accept()

    def done(self, resultado):
        for t in list(self._hilos):      # no cerrar con una consulta a medias
            t.wait(8000)
        super().done(resultado)
