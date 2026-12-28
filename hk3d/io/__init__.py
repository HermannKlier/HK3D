# -*- coding: utf-8 -*-
"""Salidas de fabricación de HK3D (M6: `hk3d/io`).

- `hk3d/io/stl.py` — export STL binario desde `kernel.tessellate` (S1).
- `hk3d/io/threemf.py` — export 3MF (ZIP con `[Content_Types].xml`,
  `_rels/.rels` y `3D/3dmodel.model` en mm) (S1).
- `hk3d/io/buildability.py` — chequeo de imprimibilidad: overhangs, pared mínima
  y puentes (S2).

Firmas públicas (para CAM, planos y UI):

- `export_stl(shape, path, kernel=None, deflection=0.1, angular_deflection=0.1, topo=None) -> str`
- `export_3mf(shape, path, kernel=None, deflection=0.1, angular_deflection=0.1, topo=None, unit="millimeter") -> str`
- `check(shape, min_wall_mm=1.2, max_overhang_deg=45.0, build_dir=(0,0,1), topo=None) -> dict`
"""

from .buildability import DEFAULT_MAX_OVERHANG_DEG, DEFAULT_MIN_WALL_MM, check
from .stl import edge_topology, export_stl, mesh_volume, tessellate_shape, write_stl
from .threemf import export_3mf, write_3mf

__all__ = [
    "DEFAULT_MAX_OVERHANG_DEG",
    "DEFAULT_MIN_WALL_MM",
    "check",
    "edge_topology",
    "export_3mf",
    "export_stl",
    "mesh_volume",
    "tessellate_shape",
    "write_3mf",
    "write_stl",
]
