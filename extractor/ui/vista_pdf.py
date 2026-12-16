"""Vista previa de la página del PDF de donde salió cada cifra."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QScrollArea


class VistaPDF(QScrollArea):
    """Muestra la página del PDF ajustada al ancho del panel, con la fila resaltada."""

    def __init__(self):
        super().__init__()
        self.etq = QLabel("La página del PDF aparecerá aquí.")
        self.etq.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.etq.setStyleSheet("color:#6B7080; padding: 4px;")
        self.setWidget(self.etq)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._cache = {}
        self._actual = None

    def limpiar(self):
        self._actual = None
        self.etq.setPixmap(QPixmap())
        self.etq.setText("La página del PDF aparecerá aquí.")

    def mensaje(self, html: str):
        """Texto con enlaces, para informes descargados de la SEC (no hay página de PDF)."""
        self._actual = None
        self.etq.setPixmap(QPixmap())
        self.etq.setTextFormat(Qt.RichText)
        self.etq.setOpenExternalLinks(True)
        self.etq.setWordWrap(True)
        self.etq.setText(html)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._actual:
            self.mostrar(*self._actual, desplazar=False)

    def mostrar(self, ruta: str, pagina: int, caja=None, desplazar=True):
        self._actual = (ruta, pagina, caja)
        ancho = max(320, self.viewport().width() - 14)
        dpr = max(1.0, self.devicePixelRatioF())
        clave = (ruta, pagina, ancho, dpr)
        try:
            if clave not in self._cache:
                with pymupdf.open(ruta) as doc:
                    pag = doc[pagina]
                    zoom = ancho / pag.rect.width
                    pix = pag.get_pixmap(matrix=pymupdf.Matrix(zoom * dpr, zoom * dpr), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                if len(self._cache) > 10:
                    self._cache.clear()
                pm0 = QPixmap.fromImage(img)
                pm0.setDevicePixelRatio(dpr)
                self._cache[clave] = (pm0, zoom)
        except Exception:  # noqa: BLE001
            self.limpiar()
            return
        pm0, zoom = self._cache[clave]
        pm = QPixmap(pm0)
        y = 0
        if caja:
            p = QPainter(pm)
            x0, y0, x1, y1 = (c * zoom for c in caja)
            p.fillRect(int(x0) - 5, int(y0) - 2, int(x1 - x0) + 10, int(y1 - y0) + 4, QColor(255, 214, 0, 90))
            p.setPen(QPen(QColor("#E0A800"), 1.2))
            p.drawRect(int(x0) - 5, int(y0) - 2, int(x1 - x0) + 10, int(y1 - y0) + 4)
            p.end()
            y = int(y0)
        self.etq.setText("")
        self.etq.setPixmap(pm)
        if caja and desplazar:
            self.verticalScrollBar().setValue(max(0, y - self.viewport().height() // 2))
