# -*- coding: utf-8 -*-
"""Núcleo de HK3D: documento, grafo de features, historial, unidades y errores.

Exports mínimos: el resto se importa del módulo correspondiente
(`hk3d.core.model`, `hk3d.core.graph`, `hk3d.core.serialize`,
`hk3d.core.history`, `hk3d.core.parameters`, `hk3d.core.units`).
"""

from .errors import (
    BrokenReference,
    CycleError,
    ExpressionError,
    Hk3dError,
    InvalidFormat,
    KernelError,
    ParameterCycle,
)
from .graph import ApplyContext, RecomputeReport, recompute, topo_order
from .history import History
from .model import Document, Feature, Repository, Result, geometry_hash
from .parameters import evaluate, evaluate_parameters
from .serialize import load, save
from .units import to_deg, to_mm

__all__ = [
    "ApplyContext",
    "BrokenReference",
    "CycleError",
    "Document",
    "ExpressionError",
    "Feature",
    "Hk3dError",
    "History",
    "InvalidFormat",
    "KernelError",
    "ParameterCycle",
    "RecomputeReport",
    "Repository",
    "Result",
    "evaluate",
    "evaluate_parameters",
    "geometry_hash",
    "load",
    "recompute",
    "save",
    "to_deg",
    "to_mm",
    "topo_order",
]
