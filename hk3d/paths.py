# -*- coding: utf-8 -*-
"""Rutas a los motores externos instalados en esta máquina.

Todos los caminos se pueden sobreescribir con variables de entorno,
para portar HK3D a otra estación sin tocar código.
"""

import os
from pathlib import Path

# Bundle de FreeCAD (trae freecadcmd, python y el solver ccx de CalculiX).
_FREECAD_BIN = Path(
    os.environ.get(
        "HK3D_FREECAD_BIN",
        "/Applications/FreeCAD.app/Contents/Resources/bin",
    )
)

FREECAD_CMD = _FREECAD_BIN / "freecadcmd"  # FreeCAD headless (sin GUI)
CCX = _FREECAD_BIN / "ccx"                 # CalculiX (solver FEA)

# Gmsh se usa vía su API Python (paquete pip `gmsh` dentro del venv de HK3D);
# el binario de brew queda como respaldo si se prefiere CLI.
GMSH_BIN = os.environ.get("HK3D_GMSH_BIN", "gmsh")

# Directorio de trabajo por defecto para estudios (se crea si no existe).
WORKDIR = Path(os.environ.get("HK3D_WORKDIR", Path(__file__).resolve().parent.parent / "estudios"))
