# -*- coding: utf-8 -*-
"""Capa kernel de HK3D: protocolo (`backend.py`), helpers de forma (`shapes.py`)
e implementación OCCT en proceso (`occ.py`).

`occ` se expone de forma perezosa (`__getattr__`) para que importar
`hk3d.kernel.shapes` desde `hk3d/core/topo_id.py` no arrastre OCP hasta que se
necesite el backend.
"""

from .backend import KernelBackend
from .shapes import (
    Tessellation,
    angle_between_deg,
    bbox_contains,
    curve_form,
    edge_centroid,
    edge_curve_points,
    edge_endpoints,
    edge_length,
    face_area,
    face_centroid,
    face_normal,
    point_distance,
    shape_area,
    shape_bbox,
    shape_center_of_mass,
    shape_kind,
    shape_volume,
    surface_form,
    unique_subshapes,
    vertex_point,
)

__all__ = [
    "KernelBackend",
    "Tessellation",
    "angle_between_deg",
    "bbox_contains",
    "curve_form",
    "edge_centroid",
    "edge_curve_points",
    "edge_endpoints",
    "edge_length",
    "face_area",
    "face_centroid",
    "face_normal",
    "point_distance",
    "shape_area",
    "shape_bbox",
    "shape_center_of_mass",
    "shape_kind",
    "shape_volume",
    "surface_form",
    "unique_subshapes",
    "vertex_point",
    "occ",
    "OccBackend",
]

_LAZY = {"occ": "hk3d.kernel.occ", "OccBackend": "hk3d.kernel.occ"}


def __getattr__(name):
    """Import perezoso de `occ` / `OccBackend` (evita cargar OCP sin usarlo)."""
    if name in _LAZY:
        import importlib

        module = importlib.import_module(_LAZY[name])
        return module if name == "occ" else getattr(module, name)
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
