# -*- coding: utf-8 -*-
"""Croquis 2D de HK3D: entidades serializables (S1) y solver de restricciones (S2).

Importar este paquete registra la implementación de la feature `"sketch"` en el
registro global de `hk3d/core/graph.py`.

Puntos de entrada:
- `Sketch`, `Point`, `Line`, `Circle`, `Arc`, `Spline`: entidades 2D
  serializables en `hk3d/1` (los puntos se referencian por id).
- `solve(sketch, values=None, parameters=None) -> SolveResult`: resuelve las
  restricciones con `scipy.optimize.least_squares` y Jacobiano analítico.
- `sketch_profile(doc, feature_id) -> list[(float, float)]`: contorno exterior
  cerrado del croquis (lista vacía si no está cerrado).
- `SketchFeatureImpl`: implementación de la feature `"sketch"`.
"""

from .entities import (
    Arc,
    Circle,
    Line,
    Point,
    Sketch,
    Spline,
    default_plane,
    entity_from_dict,
)
from .feature import SketchFeatureImpl, closed_outer_contour, sketch_profile
from .solver import (
    CONFLICT_TOL,
    CONSTRAINT_TYPES,
    RESIDUAL_TOL,
    SketchSystem,
    SolveResult,
    resolve_value,
    solve,
)

__all__ = [
    "Arc",
    "CONFLICT_TOL",
    "CONSTRAINT_TYPES",
    "Circle",
    "Line",
    "Point",
    "RESIDUAL_TOL",
    "Sketch",
    "SketchFeatureImpl",
    "SketchSystem",
    "SolveResult",
    "Spline",
    "closed_outer_contour",
    "default_plane",
    "entity_from_dict",
    "resolve_value",
    "sketch_profile",
    "solve",
]
