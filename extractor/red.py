"""Consultas a sitios web distintos de la SEC (precios, tasas de interés…).

No envía ningún dato del usuario.  Las consultas a la SEC, que exigen
identificarse, van aparte en sec.py.
"""
from __future__ import annotations

import http.client
import socket
import urllib.parse

from .sec import contexto_ssl

AGENTE = "Mozilla/5.0"


class _ConexionIPv4(http.client.HTTPSConnection):
    """Conexión HTTPS que usa IPv4.

    En redes sin salida IPv6 la biblioteca estándar prueba primero cada dirección IPv6 y espera a
    que venza, lo que convierte una consulta de un segundo en casi un minuto.
    """

    def connect(self):
        ultimo = None
        for *_, destino in socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM):
            try:
                crudo = socket.create_connection(destino[:2], self.timeout)
                self.sock = self._context.wrap_socket(crudo, server_hostname=self.host)
                return
            except OSError as e:
                ultimo = e
        raise ultimo or OSError("sin dirección IPv4")


def obtener(url: str, espera: int = 30) -> bytes:
    """Contenido de una página.  Lanza LookupError si no existe y RuntimeError si el sitio falla."""
    partes = urllib.parse.urlsplit(url)
    conexion = _ConexionIPv4(partes.hostname, 443, timeout=espera, context=contexto_ssl())
    ruta = partes.path + (f"?{partes.query}" if partes.query else "")
    try:
        conexion.request("GET", ruta, headers={"User-Agent": AGENTE})
        respuesta = conexion.getresponse()
        cuerpo = respuesta.read()
    except (OSError, http.client.HTTPException) as e:
        raise RuntimeError(f"sin conexión con {partes.hostname} ({e})") from e
    finally:
        conexion.close()
    if respuesta.status == 404:
        raise LookupError(f"{partes.hostname} no tiene ese dato")
    if respuesta.status != 200:
        raise RuntimeError(f"{partes.hostname} respondió con error {respuesta.status}")
    return cuerpo
