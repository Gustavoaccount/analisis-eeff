"""Diálogo del reporte resumen: qué informes y qué partidas incluir."""
from __future__ import annotations

import json
import os
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import resumen
from ..config import ajustes
from ..modelos import ESTADOS
from .dialogos import botones, con_extension
from .estilo import etiqueta, negrita


class DialogoResumen(QDialog):
    """Elegir informes y partidas para el reporte resumen."""

    def __init__(self, padre, docs, carpeta):
        super().__init__(padre)
        self.setWindowTitle("Reporte resumen")
        self.resize(1080, 720)
        self.series = resumen.preparar(docs)
        self._armando = False                 # True mientras se rellenan las listas: se ignoran sus señales
        self.marcadas = set(self._leer_ajuste("resumen_ultima", []))
        self.guardadas = dict(self._leer_ajuste("resumen_selecciones", {}))
        v = QVBoxLayout(self)
        v.addWidget(etiqueta("Reporte resumen: la evolución de las partidas que elijas", "titulo"))
        v.addWidget(etiqueta("Una fila por informe, del más antiguo al más reciente, y una columna por partida. "
                             "Cada cifra figura tal como la presenta su informe, en USD millones.", "sub"))
        paneles = QSplitter(Qt.Horizontal)
        paneles.setChildrenCollapsible(False)
        paneles.addWidget(self._panel_informes())
        paneles.addWidget(self._panel_partidas())
        paneles.setStretchFactor(0, 3)
        paneles.setStretchFactor(1, 6)
        paneles.setSizes([380, 700])
        v.addWidget(paneles, 1)
        self._poner_opciones(v, carpeta)
        bb = botones(self, "Generar reporte")
        self.b_ok = bb.button(QDialogButtonBox.Ok)
        v.addWidget(bb)
        self._llenar_guardadas()
        self._llenar_arbol()

    @staticmethod
    def _leer_ajuste(nombre: str, por_defecto):
        try:
            return json.loads(ajustes().value(nombre, "", type=str))
        except ValueError:
            return por_defecto

    def _panel_informes(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(QLabel("<b>1. Informes</b>"))
        fila = QHBoxLayout()
        for texto, formularios in (("Todos", ("10-K", "10-Q")), ("Ninguno", ()), ("Solo 10-K", ("10-K",)),
                                   ("Solo 10-Q", ("10-Q",))):
            b = QPushButton(texto)
            b.clicked.connect(partial(self._marcar_informes, formularios))
            fila.addWidget(b)
        fila.addStretch(1)
        v.addLayout(fila)
        self.lista = QListWidget()
        for serie in self.series:
            for inf in sorted(serie.informes, key=lambda i: i.fin, reverse=True):
                periodo = "Anual" if inf.formulario == "10-K" else (f"Q{inf.trimestre}" if inf.trimestre else "")
                it = QListWidgetItem(f"{(inf.resultado or ' ')[:1]}  {serie.clave} · {inf.nombre} · {periodo} · "
                                     f"{inf.fin.strftime('%d/%m/%Y')}")
                it.setToolTip(f"Cierre del período: {inf.fin.strftime('%d/%m/%Y')}\nVerificación: "
                              f"{inf.resultado or 'sin dato'}")
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked)
                it.setData(Qt.UserRole, inf)
                self.lista.addItem(it)
        self.lista.itemChanged.connect(self._informes_cambiados)
        v.addWidget(self.lista, 1)
        return panel

    def _panel_partidas(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(QLabel("<b>2. Partidas</b>"))
        self.txt_buscar = QLineEdit()
        self.txt_buscar.setPlaceholderText("Buscar en inglés o en español: revenue, inventarios, efectivo…")
        self.txt_buscar.textChanged.connect(self._filtrar)
        b_ninguna = QPushButton("Quitar todas")
        b_ninguna.clicked.connect(self._quitar_todas)
        fila = QHBoxLayout()
        fila.addWidget(self.txt_buscar, 1)
        fila.addWidget(b_ninguna)
        v.addLayout(fila)
        self.arbol = QTreeWidget()
        self.arbol.setHeaderLabels(["Partida (como figura en el informe)", "Nombre en español", "Con dato"])
        self.arbol.headerItem().setToolTip(2, "En cuántos de los informes marcados aparece la partida")
        self.arbol.setAlternatingRowColors(True)
        for j, modo in enumerate((QHeaderView.Stretch, QHeaderView.Stretch, QHeaderView.ResizeToContents)):
            self.arbol.header().setSectionResizeMode(j, modo)
        self.arbol.itemChanged.connect(self._partida_cambiada)
        v.addWidget(self.arbol, 1)
        self.cmb_guardadas = QComboBox()
        self.cmb_guardadas.setMinimumWidth(220)
        self.cmb_guardadas.activated.connect(self._aplicar_guardada)
        b_guardar = QPushButton("Guardar selección…")
        b_guardar.clicked.connect(self._guardar_seleccion)
        b_borrar = QPushButton("Eliminar")
        b_borrar.clicked.connect(self._borrar_guardada)
        fila = QHBoxLayout()
        fila.addWidget(QLabel("Selección guardada:"))
        fila.addWidget(self.cmb_guardadas, 1)
        fila.addWidget(b_guardar)
        fila.addWidget(b_borrar)
        v.addLayout(fila)
        return panel

    def _poner_opciones(self, v: QVBoxLayout, carpeta: str):
        s = ajustes()
        self.rb_acum = QRadioButton("Acumulado del año fiscal (3, 6 y 9 meses)")
        self.rb_trim = QRadioButton("Solo el trimestre, cuando el informe lo presenta")
        grupo = QButtonGroup(self)
        grupo.addButton(self.rb_acum)
        grupo.addButton(self.rb_trim)
        por_trimestre = s.value("resumen_modo", "acumulado", type=str) == "trimestre"
        (self.rb_trim if por_trimestre else self.rb_acum).setChecked(True)
        fila = QHBoxLayout()
        fila.addWidget(QLabel("Resultados y flujos de efectivo en los 10-Q:"))
        fila.addWidget(self.rb_acum)
        fila.addWidget(self.rb_trim)
        fila.addStretch(1)
        v.addLayout(fila)
        self.chk_precios = QCheckBox("Incluir el precio de cierre de la acción en la fecha de cierre y en la de "
                                     "presentación (necesita internet; fuente no oficial: Yahoo Finance)")
        self.chk_precios.setChecked(s.value("resumen_precios", True, type=bool))
        v.addWidget(self.chk_precios)
        self.chk_graficos = QCheckBox("Incluir un gráfico de evolución por partida")
        self.chk_graficos.setChecked(s.value("resumen_graficos", True, type=bool))
        v.addWidget(self.chk_graficos)
        nombres = "-".join(x.clave for x in self.series[:3]) or "empresa"
        self.txt_ruta = QLineEdit(os.path.join(s.value("carpeta_resumen", carpeta, type=str),
                                               f"Reporte resumen {nombres}.xlsx"))
        b = QPushButton("Elegir…")
        b.clicked.connect(self._elegir_ruta)
        fila = QHBoxLayout()
        fila.addWidget(QLabel("Guardar en:"))
        fila.addWidget(self.txt_ruta, 1)
        fila.addWidget(b)
        v.addLayout(fila)
        self.chk_abrir = QCheckBox("Abrir el Excel al terminar")
        self.chk_abrir.setChecked(s.value("abrir_excel", True, type=bool))
        self.lbl_cuenta = QLabel()
        self.lbl_cuenta.setObjectName("sub")
        fila = QHBoxLayout()
        fila.addWidget(self.chk_abrir)
        fila.addStretch(1)
        fila.addWidget(self.lbl_cuenta)
        v.addLayout(fila)

    # ---- informes
    def informes_elegidos(self) -> list:
        return [self.lista.item(i).data(Qt.UserRole).doc for i in range(self.lista.count())
                if self.lista.item(i).checkState() == Qt.Checked]

    def _marcar_informes(self, formularios: tuple, _pulsado: bool = False):
        self._armando = True
        for i in range(self.lista.count()):
            it = self.lista.item(i)
            it.setCheckState(Qt.Checked if it.data(Qt.UserRole).formulario in formularios else Qt.Unchecked)
        self._armando = False
        self._llenar_arbol()

    def _informes_cambiados(self, _item):
        if not self._armando:
            self._llenar_arbol()

    # ---- partidas
    def _llenar_arbol(self):
        """Muestra las partidas que tienen dato en los informes marcados, agrupadas por estado."""
        self._armando = True
        self.arbol.clear()
        grupos = {}
        self.disponibles = resumen.partidas_disponibles(self.series, set(self.informes_elegidos()))
        for p in self.disponibles:
            padre = grupos.get(p.tipo)
            if padre is None:
                padre = grupos[p.tipo] = QTreeWidgetItem(self.arbol, [ESTADOS[p.tipo], "", ""])
                padre.setFlags(padre.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
                padre.setFont(0, negrita())
                padre.setExpanded(True)
            hijo = QTreeWidgetItem(padre, [p.titulo, p.espanol or "—", str(p.informes)])
            hijo.setFlags(hijo.flags() | Qt.ItemIsUserCheckable)
            hijo.setCheckState(0, Qt.Checked if p.clave in self.marcadas else Qt.Unchecked)
            hijo.setData(0, Qt.UserRole, p.clave)
            hijo.setTextAlignment(2, Qt.AlignCenter)
            if len(self.series) > 1:
                hijo.setToolTip(0, "Empresas: " + ", ".join(p.empresas))
        self._armando = False
        self._filtrar()
        self._contar()

    def _partida_cambiada(self, item, _columna):
        if self._armando:
            return
        clave = item.data(0, Qt.UserRole)
        if clave:                                   # las cabeceras de grupo cambian a sus hijas una a una
            (self.marcadas.add if item.checkState(0) == Qt.Checked else self.marcadas.discard)(clave)
            self._contar()

    def _quitar_todas(self):
        self.marcadas.clear()
        self._llenar_arbol()

    def _filtrar(self, *_):
        palabras = self.txt_buscar.text().lower().split()
        for g in range(self.arbol.topLevelItemCount()):
            padre, visibles = self.arbol.topLevelItem(g), 0
            for h in range(padre.childCount()):
                hijo = padre.child(h)
                texto = (hijo.text(0) + " " + hijo.text(1)).lower()
                ver = all(p in texto for p in palabras)
                hijo.setHidden(not ver)
                visibles += ver
            padre.setHidden(not visibles)

    def claves_elegidas(self) -> list:
        """Las marcadas que existen en los informes elegidos, en el orden de los estados."""
        return [p.clave for p in self.disponibles if p.clave in self.marcadas]

    def _contar(self):
        n, m = len(self.claves_elegidas()), len(self.informes_elegidos())
        self.lbl_cuenta.setText(f"{m} informe(s) y {n} partida(s) elegidas")
        self.b_ok.setEnabled(bool(n and m))

    # ---- selecciones guardadas
    def _llenar_guardadas(self):
        self.cmb_guardadas.clear()
        self.cmb_guardadas.addItem("(elige una para aplicarla)")
        self.cmb_guardadas.addItems(sorted(self.guardadas))

    def _aplicar_guardada(self, i):
        nombre = self.cmb_guardadas.itemText(i)
        if nombre in self.guardadas:
            self.marcadas = set(self.guardadas[nombre])
            self._llenar_arbol()
            faltan = len(self.marcadas) - len(self.claves_elegidas())
            if faltan:
                QMessageBox.information(self, "Selección guardada",
                                        f"{faltan} partida(s) de esa selección no figuran en estos informes.")

    def _guardar_seleccion(self):
        if not self.claves_elegidas():
            QMessageBox.information(self, "Guardar selección", "Marca primero las partidas.")
            return
        actual = self.cmb_guardadas.currentText() if self.cmb_guardadas.currentIndex() > 0 else ""
        nombre, bien = QInputDialog.getText(self, "Guardar selección", "Nombre de esta selección de partidas:",
                                            text=actual)
        nombre = nombre.strip()
        if not bien or not nombre:
            return
        self.guardadas[nombre] = self.claves_elegidas()
        ajustes().setValue("resumen_selecciones", json.dumps(self.guardadas, ensure_ascii=False))
        self._llenar_guardadas()
        self.cmb_guardadas.setCurrentText(nombre)

    def _borrar_guardada(self):
        nombre = self.cmb_guardadas.currentText()
        if nombre in self.guardadas:
            del self.guardadas[nombre]
            ajustes().setValue("resumen_selecciones", json.dumps(self.guardadas, ensure_ascii=False))
            self._llenar_guardadas()

    # ---- salida
    def _elegir_ruta(self):
        ruta, _ = QFileDialog.getSaveFileName(self, "Archivo de Excel", self.txt_ruta.text(), "Libro de Excel (*.xlsx)")
        if ruta:
            self.txt_ruta.setText(con_extension(ruta))

    def aceptar(self):
        ruta = self.txt_ruta.text().strip()
        if not ruta or not self.claves_elegidas() or not self.informes_elegidos():
            return
        s = ajustes()
        s.setValue("resumen_ultima", json.dumps(sorted(self.marcadas), ensure_ascii=False))
        s.setValue("resumen_modo", self.modo)
        s.setValue("resumen_precios", self.chk_precios.isChecked())
        s.setValue("resumen_graficos", self.chk_graficos.isChecked())
        s.setValue("carpeta_resumen", os.path.dirname(ruta))
        s.setValue("abrir_excel", self.chk_abrir.isChecked())
        self.accept()

    @property
    def modo(self) -> str:
        return "trimestre" if self.rb_trim.isChecked() else "acumulado"

    @property
    def ruta(self) -> str:
        return self.txt_ruta.text().strip()
