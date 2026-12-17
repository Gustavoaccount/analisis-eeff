"""Diálogos de configuración y de exportación."""
from __future__ import annotations

import os
import re

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from ..config import ajustes, correo, usar_sec
from .estilo import etiqueta


def botones(dialogo: QDialog, aceptar: str) -> QDialogButtonBox:
    """Botones «aceptar» y «Cancelar» conectados a `dialogo.aceptar` y `dialogo.reject`."""
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(aceptar)
    bb.button(QDialogButtonBox.Ok).setMinimumWidth(30 + 9 * len(aceptar))  # la negrita no cabe en el ancho normal
    bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
    bb.accepted.connect(dialogo.aceptar)
    bb.rejected.connect(dialogo.reject)
    return bb


def elegir_excel(dialogo: QDialog, campo: QLineEdit, opciones=None):
    """Botón «Elegir…»: pregunta dónde guardar y escribe la ruta en el campo."""
    ruta, _ = QFileDialog.getSaveFileName(dialogo, "Archivo de Excel", campo.text(), "Libro de Excel (*.xlsx)",
                                          options=opciones or QFileDialog.Options())
    if ruta:
        campo.setText(con_extension(ruta))


def con_extension(ruta: str) -> str:
    return ruta if ruta.lower().endswith(".xlsx") else ruta + ".xlsx"


class DialogoConfig(QDialog):
    """Correo de contacto para la SEC y verificación en línea."""

    def __init__(self, padre):
        super().__init__(padre)
        self.setWindowTitle("Configuración")
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        self.chk_sec = QCheckBox("Verificar las cifras contra los datos oficiales de la SEC (requiere internet)")
        self.chk_sec.setChecked(usar_sec())
        v.addWidget(self.chk_sec)
        v.addWidget(etiqueta(
            "La SEC pide que los programas se identifiquen con un correo de contacto. Si lo escribes, "
            "el programa descarga el archivo de datos completo del informe y puede confirmar casi todas "
            "las cifras. Si lo dejas vacío, usa la consulta pública, que confirma totales y cuentas "
            "principales pero no los desgloses. El correo solo se envía a sec.gov.", "sub"))
        f = QFormLayout()
        self.txt_correo = QLineEdit(correo())
        self.txt_correo.setPlaceholderText("nombre@ejemplo.com (opcional)")
        f.addRow("Correo de contacto:", self.txt_correo)
        v.addLayout(f)
        v.addWidget(botones(self, "Guardar"))

    def aceptar(self):
        nuevo = self.txt_correo.text().strip()
        if nuevo and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", nuevo):
            QMessageBox.warning(self, "Correo", "El correo no parece válido. Corrígelo o déjalo vacío.")
            return
        s = ajustes()
        s.setValue("usar_sec", self.chk_sec.isChecked())
        s.setValue("correo", nuevo)
        self.accept()


class DialogoExportar(QDialog):
    """Excel nuevo o maestro, y dónde guardarlo."""

    def __init__(self, padre, n_docs, carpeta):
        super().__init__(padre)
        self.setWindowTitle("Exportar a Excel")
        self.setMinimumWidth(620)
        s = ajustes()
        self.carpeta = carpeta
        v = QVBoxLayout(self)
        v.addWidget(etiqueta(f"Se exportarán {n_docs} documento(s).", "titulo"))
        self.rb_nuevo = QRadioButton("Crear un Excel nuevo solo con estos documentos")
        self.rb_maestro = QRadioButton("Agregar al Excel maestro (acumula todos los informes en un solo libro)")
        grupo = QButtonGroup(self)
        grupo.addButton(self.rb_nuevo)
        grupo.addButton(self.rb_maestro)
        modo = s.value("modo_exportar", "nuevo", type=str)
        (self.rb_maestro if modo == "maestro" else self.rb_nuevo).setChecked(True)
        v.addWidget(self.rb_nuevo)
        v.addWidget(self.rb_maestro)
        fila = QHBoxLayout()
        self.txt_ruta = QLineEdit()
        b = QPushButton("Elegir…")
        b.clicked.connect(self.elegir)
        fila.addWidget(self.txt_ruta, 1)
        fila.addWidget(b)
        v.addLayout(fila)
        self.nota = etiqueta("", "sub")
        v.addWidget(self.nota)
        self.chk_abrir = QCheckBox("Abrir el Excel al terminar")
        self.chk_abrir.setChecked(s.value("abrir_excel", True, type=bool))
        v.addWidget(self.chk_abrir)
        v.addWidget(botones(self, "Exportar"))
        self.rb_nuevo.toggled.connect(self.cambiar_modo)
        self.cambiar_modo()

    def cambiar_modo(self):
        s = ajustes()
        if self.rb_maestro.isChecked():
            ruta = s.value("ruta_maestro", os.path.join(self.carpeta, "Estados financieros - maestro.xlsx"), type=str)
            self.nota.setText("Si el archivo ya existe, se añaden los informes nuevos sin duplicar datos y se "
                              "guarda antes una copia «(respaldo)». Las hojas Documentos, Base de datos, "
                              "Verificación, Diccionario y las series de cada empresa (Trimestral, Anual e "
                              "Indicadores) se regeneran: haz tus análisis en otras hojas o en otro libro.")
        else:
            ruta = os.path.join(s.value("carpeta_nuevo", self.carpeta, type=str), "Estados financieros.xlsx")
            self.nota.setText("Se crea un libro nuevo. Si ya existe un archivo con ese nombre, se reemplaza.")
        self.txt_ruta.setText(ruta)

    def elegir(self):
        elegir_excel(self, self.txt_ruta, QFileDialog.DontConfirmOverwrite if self.rb_maestro.isChecked() else None)

    def aceptar(self):
        ruta = self.txt_ruta.text().strip()
        if not ruta:
            return
        s = ajustes()
        s.setValue("modo_exportar", "maestro" if self.rb_maestro.isChecked() else "nuevo")
        s.setValue("abrir_excel", self.chk_abrir.isChecked())
        if self.rb_maestro.isChecked():
            s.setValue("ruta_maestro", ruta)
        else:
            s.setValue("carpeta_nuevo", os.path.dirname(ruta))
        self.accept()

    @property
    def ruta(self):
        return self.txt_ruta.text().strip()

    @property
    def maestro(self):
        return self.rb_maestro.isChecked()


class DialogoAnalisis(QDialog):
    """Análisis financiero: qué incluye, si consulta datos de mercado y dónde guardarlo."""

    def __init__(self, padre, docs, carpeta):
        super().__init__(padre)
        self.setWindowTitle("Análisis financiero")
        self.setMinimumWidth(640)
        s = ajustes()
        anios = {}
        for d in docs:
            if d.formulario == "10-K" and d.fin_periodo:
                anios.setdefault(d.ticker or d.empresa, set()).add(d.anio_fiscal or d.fin_periodo.year)
        v = QVBoxLayout(self)
        v.addWidget(etiqueta("Gráficos, ratios, DuPont, análisis vertical y horizontal, WACC, ROIC y EVA", "titulo"))
        v.addWidget(etiqueta("Se usan los informes anuales (10-K) cargados. Cuantos más años cargues, más completa "
                             "es la evolución.", "sub"))
        for empresa, lista in anios.items():
            v.addWidget(etiqueta(f"•  {empresa}: años fiscales {', '.join(map(str, sorted(lista)))}"))
        self.chk_mercado = QCheckBox("Calcular WACC, ROIC y EVA (consulta en internet la tasa del Tesoro, la prima de "
                                     "riesgo,\nel precio de la acción y las betas)")
        self.chk_mercado.setChecked(s.value("analisis_mercado", True, type=bool))
        v.addWidget(self.chk_mercado)
        v.addWidget(etiqueta("Fuentes: Departamento del Tesoro de EE. UU., Aswath Damodaran (NYU Stern) y Yahoo "
                             "Finance, que no es oficial. Solo se envía el ticker. Todos los supuestos se pueden "
                             "cambiar en el Excel: también si el WACC usa la beta de la industria o la de la "
                             "empresa. La primera vez descarga la lista de industrias (8 MB).", "sub"))
        nombres = "-".join(list(anios)[:3]) or "empresa"
        self.txt_ruta = QLineEdit(os.path.join(s.value("carpeta_analisis", carpeta, type=str),
                                               f"Análisis financiero {nombres}.xlsx"))
        b = QPushButton("Elegir…")
        b.clicked.connect(lambda: elegir_excel(self, self.txt_ruta))
        fila = QHBoxLayout()
        fila.addWidget(self.txt_ruta, 1)
        fila.addWidget(b)
        v.addLayout(fila)
        self.chk_abrir = QCheckBox("Abrir el Excel al terminar")
        self.chk_abrir.setChecked(s.value("abrir_excel", True, type=bool))
        v.addWidget(self.chk_abrir)
        v.addWidget(botones(self, "Generar análisis"))

    def aceptar(self):
        if not self.ruta:
            return
        s = ajustes()
        s.setValue("analisis_mercado", self.chk_mercado.isChecked())
        s.setValue("carpeta_analisis", os.path.dirname(self.ruta))
        s.setValue("abrir_excel", self.chk_abrir.isChecked())
        self.accept()

    @property
    def ruta(self) -> str:
        return self.txt_ruta.text().strip()
