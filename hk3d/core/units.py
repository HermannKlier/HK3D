# -*- coding: utf-8 -*-
"""Unidades internas de HK3D y conversiones de presentación (S8).

Unidades internas del documento: longitud en mm, ángulo en deg, fuerza en N y
tensión en MPa. Las expresiones de parámetros y los kernels trabajan siempre en
unidades internas; `to_mm` / `to_deg` convierten valores de presentación
(pulgadas, radianes, etc.) a esas unidades internas.

Depende solo de la stdlib (`math`). Unidad desconocida -> `ValueError`.
"""

import math

LENGTH = "mm"
ANGLE = "deg"
FORCE = "N"
STRESS = "MPa"

INTERNAL_UNITS = {"length": LENGTH, "angle": ANGLE, "force": FORCE, "stress": STRESS}

_LENGTH_TO_MM = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "um": 0.001,
    "µm": 0.001,
    "nm": 1e-6,
    "in": 25.4,
    "inch": 25.4,
    "ft": 304.8,
    "mil": 0.0254,
}

_DEG_ALIASES = ("deg", "degree", "degrees", "º", "°")
_RAD_ALIASES = ("rad", "radian", "radians")


def to_mm(value, unit=LENGTH):
    """Convierte una longitud en `unit` a milímetros (unidad interna)."""
    key = str(unit).strip().lower()
    if key not in _LENGTH_TO_MM:
        raise ValueError("unidad de longitud desconocida: %r" % (unit,))
    return float(value) * _LENGTH_TO_MM[key]


def to_deg(value, unit=ANGLE):
    """Convierte un ángulo en `unit` a grados (unidad interna)."""
    key = str(unit).strip().lower()
    if key in _DEG_ALIASES:
        return float(value)
    if key in _RAD_ALIASES:
        return math.degrees(float(value))
    raise ValueError("unidad de ángulo desconocida: %r" % (unit,))
