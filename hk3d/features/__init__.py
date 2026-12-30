# -*- coding: utf-8 -*-
"""Features de HK3D (M3): registro por tipo en el registro global del grafo.

Importar este paquete registra (`hk3d/core/graph.py::register_impl`) las
implementaciones de todos los tipos de feature de M3:

- `sketch` (vía `hk3d.sketch`): croquis 2D con solver de restricciones (S1/S2);
- `extrude`, `revolve`, `fillet`, `shell`, `chamfer`, `boolean`, `hole`,
  `pattern`, `mirror`: features base con volúmenes exactos (S3) y referencias
  por `TopoId` entre features (S4).

Depende de: hk3d/core/graph.py, hk3d/sketch/* y los módulos de este paquete.
"""

from .. import sketch  # noqa: F401  (registra la feature "sketch")
from ..core.graph import register_impl
from .boolean import BOOLEAN_IMPL
from .chamfer import CHAMFER_IMPL
from .extrude import EXTRUDE_IMPL
from .fillet import FILLET_IMPL
from .hole import HOLE_IMPL
from .loft import LOFT_IMPL
from .mirror import MIRROR_IMPL
from .pattern import PATTERN_IMPL
from .revolve import REVOLVE_IMPL
from .shell import SHELL_IMPL
from .surfaces import (
    NURBS_SURFACE_IMPL,
    SEW_IMPL,
    SURFACE_BOOLEAN_IMPL,
    SURFACE_LOFT_IMPL,
    SURFACE_SWEEP_IMPL,
    THICKNESS_IMPL,
    SURFACE_BOOLEAN_IMPL,
    SEW_IMPL,
    NURBS_SURFACE_IMPL,
)
from .sweep import SWEEP_IMPL

__all__ = [
    "BOOLEAN_IMPL",
    "CHAMFER_IMPL",
    "EXTRUDE_IMPL",
    "FILLET_IMPL",
    "HOLE_IMPL",
    "LOFT_IMPL",
    "MIRROR_IMPL",
    "NURBS_SURFACE_IMPL",
    "PATTERN_IMPL",
    "REVOLVE_IMPL",
    "SEW_IMPL",
    "SHELL_IMPL",
    "SURFACE_BOOLEAN_IMPL",
    "SURFACE_LOFT_IMPL",
    "SURFACE_SWEEP_IMPL",
    "SWEEP_IMPL",
    "THICKNESS_IMPL",
    "register_all",
]

#: Implementaciones propias de M3 (el croquis lo registra `hk3d.sketch`).
FEATURE_IMPLS = (
    EXTRUDE_IMPL,
    REVOLVE_IMPL,
    FILLET_IMPL,
    SHELL_IMPL,
    CHAMFER_IMPL,
    BOOLEAN_IMPL,
    HOLE_IMPL,
    PATTERN_IMPL,
    MIRROR_IMPL,
    LOFT_IMPL,
    SWEEP_IMPL,
    SURFACE_LOFT_IMPL,
    SURFACE_SWEEP_IMPL,
    THICKNESS_IMPL,
    SURFACE_BOOLEAN_IMPL,
    SEW_IMPL,
    NURBS_SURFACE_IMPL,
)


def register_all():
    """Registra todas las implementaciones de M3 en el registro global del grafo."""
    for impl in FEATURE_IMPLS:
        register_impl(impl)
    return FEATURE_IMPLS


register_all()
