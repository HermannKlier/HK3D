# -*- coding: utf-8 -*-
"""Fabricación de HK3D: slicer (OrcaSlicer) y CAM (FreeCAD Path).

Los dos motores externos se invocan SIEMPRE por subproceso (regla de licencia
docs/CONVENCIONES.md §2): OrcaSlicer por CLI (`hk3d/cam/orca.py`) y FreeCAD
Path con `freecadcmd` (`hk3d/cam/fc_path.py`). Ningún módulo de este paquete
importa FreeCAD.
"""

from . import fc_path, orca  # noqa: F401

__all__ = ["fc_path", "orca"]
