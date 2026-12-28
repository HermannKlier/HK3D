# -*- coding: utf-8 -*-
"""Tabla de configuraciones (S4 de M8): variantes del diseño por parámetros.

Una `ConfigTable` tiene una fila de encabezado con nombres de parámetros del
documento y N filas de valores. Cada fila genera una `Configuration` derivada
del documento base (mismos features, distintos `Document.parameters`).

Una fila que rompe el recompute se reporta con su número y el error, sin
abortar las demás. La tabla se serializa en `hk3d/1`.
"""

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .errors import Hk3dError, InvalidFormat
from .graph import recompute
from .model import Document, geometry_hash
from .serialize import FORMAT


@dataclass
class Configuration:
    """Una fila evaluada: parámetros, documento derivado, hash, volumen o error."""

    row: int
    values: dict
    parameters: dict
    document: object = None
    geometry_hash: object = None
    volume_mm3: object = None
    recomputed: bool = False
    error: object = None


def _volumen(reporte, kernel):
    total = 0.0
    for resultado in reporte.values():
        shape = resultado.shape
        if shape is None or isinstance(shape, (list, tuple, dict)):
            continue
        total += float(kernel.volume(shape))
    return total


class ConfigTable(object):
    """Tabla: encabezados (nombres de parámetros) + filas de valores."""

    def __init__(self, document, headers, rows, id=None):
        self.id = id or str(uuid.uuid4())
        self.document = document
        self.headers = [str(h) for h in headers]
        self.rows = [list(row) for row in rows]
        for fila in self.rows:
            if len(fila) != len(self.headers):
                raise ValueError(
                    "fila con %d valores para %d columnas (%s)"
                    % (len(fila), len(self.headers), self.headers)
                )

    def configurations(self, kernel=None):
        """Evalúa cada fila: recomputa, hashea y suma volumen (o registra error)."""
        from ..kernel.occ import OccBackend

        kernel = kernel or OccBackend()
        salida = []
        for indice, fila in enumerate(self.rows, start=1):
            valores = {nombre: valor for nombre, valor in zip(self.headers, fila)}
            documento = Document.from_dict(self.document.to_dict())
            documento.parameters.update(valores)
            configuracion = Configuration(
                row=indice,
                values=valores,
                parameters=dict(documento.parameters),
                document=documento,
            )
            try:
                reporte = recompute(documento, kernel)
                configuracion.volume_mm3 = _volumen(reporte, kernel)
                configuracion.geometry_hash = geometry_hash(documento, kernel)
                configuracion.recomputed = True
            except Hk3dError as exc:
                configuracion.error = {
                    "type": type(exc).__name__,
                    "message": str(exc),
                    "row": indice,
                }
            salida.append(configuracion)
        return salida

    # ------------------------------------------------------- serializar ---

    def to_dict(self):
        return {
            "id": self.id,
            "headers": list(self.headers),
            "rows": [list(fila) for fila in self.rows],
            "document": self.document.to_dict(),
        }

    @classmethod
    def from_dict(cls, data):
        documento = Document.from_dict(data.get("document") or {})
        return cls(
            documento,
            data.get("headers") or [],
            data.get("rows") or [],
            data.get("id"),
        )


def save_table(table, path):
    """Escribe la tabla en `hk3d/1` (`{"format": "hk3d/1", "config_table": {...}}`)."""
    ruta = Path(path)
    ruta.write_text(
        json.dumps({"format": FORMAT, "config_table": table.to_dict()}, indent=2),
        encoding="utf-8",
    )
    return ruta


def load_table(path):
    """Lee una tabla `hk3d/1`; formato inválido → InvalidFormat."""
    ruta = Path(path)
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as exc:
        raise InvalidFormat("no se pudo leer la tabla %s: %s" % (ruta, exc))
    if not isinstance(datos, dict) or datos.get("format") != FORMAT:
        raise InvalidFormat("formato inválido en %s: se esperaba %r" % (ruta, FORMAT))
    if "config_table" not in datos:
        raise InvalidFormat("%s no contiene una tabla de configuración" % ruta)
    return ConfigTable.from_dict(datos["config_table"])
