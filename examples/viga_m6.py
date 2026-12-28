# -*- coding: utf-8 -*-
"""Ejemplo M6 (S6): de la viga de M3 al G-code, con reporte de imprimibilidad.

Encadena: documento de la viga (croquis + extrude de M3) → STL → chequeo de
imprimibilidad (overhang / pared mínima / puentes) → slice con OrcaSlicer CLI
→ ruta del .gcode. Además verifica el prisma de prueba con una cara a 60°.

Uso:
    source .venv/bin/activate
    python examples/viga_m6.py
"""

import math
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.gp import gp_Pnt, gp_Vec

from examples.viga_parametrica import build_viga_document
from hk3d.cam.orca import slice_model
from hk3d.core.graph import recompute
from hk3d.io import check, export_stl
from hk3d.kernel.occ import OccBackend

#: Ángulo de la cara inclinada del prisma de prueba y largo de la pendiente.
ANGULO_PRISMA = 60.0
PENDIENTE_MM = 100.0
LARGO_PRISMA_MM = 254.0


def _viga_shape(kernel):
    """Geometría de la viga M3 (254 × 25.4 × 25.4 mm)."""
    doc = build_viga_document()[0]
    report = recompute(doc, kernel)
    for fid in reversed(list(report)):
        shape = report[fid].shape
        if shape is not None and not isinstance(shape, (list, tuple, dict)):
            return shape
    raise SystemExit("la viga M3 no produjo geometría")


def _prisma_60grados(kernel):
    """Prisma 254 mm con una cara inclinada a 60° respecto de la vertical.

    Sección en XZ: la arista (0, 50) → (86.6, 0) mide 100 mm y tiene normal
    saliente (-0.5, 0, -0.866); su área es 100 × 254 = 25400 mm².
    """
    seno = PENDIENTE_MM * math.sin(math.radians(ANGULO_PRISMA))
    coseno = PENDIENTE_MM * math.cos(math.radians(ANGULO_PRISMA))
    puntos = [
        (0.0, 100.0),
        (0.0, coseno),
        (seno, 0.0),
        (200.0, 0.0),
        (200.0, 100.0),
    ]
    poligono = BRepBuilderAPI_MakePolygon()
    for x, z in puntos:
        poligono.Add(gp_Pnt(float(x), 0.0, float(z)))
    poligono.Close()
    cara = BRepBuilderAPI_MakeFace(poligono.Wire())
    if not cara.IsDone():
        raise SystemExit("no se pudo construir el perfil del prisma")
    prisma = BRepPrimAPI_MakePrism(cara.Face(), gp_Vec(0.0, LARGO_PRISMA_MM, 0.0))
    if not prisma.IsDone():
        raise SystemExit("no se pudo extruir el prisma")
    forma = prisma.Shape()
    if not kernel.validate(forma):
        raise SystemExit("el prisma de prueba no es una geometría válida")
    return forma


def main():
    kernel = OccBackend()
    directorio = Path(tempfile.mkdtemp(prefix="hk3d-m6-"))
    print("directorio: %s" % directorio)

    viga = _viga_shape(kernel)
    stl = directorio / "viga.stl"
    export_stl(viga, str(stl))
    print("stl: %s (%d bytes)" % (stl, os.path.getsize(str(stl))))

    reporte = check(viga)
    print("overhangs: %d" % len(reporte["overhangs"]))
    print("min_wall_mm: %.2f" % (reporte["min_wall_mm"] or 0.0))

    gcode = slice_model(stl, directorio)
    texto = Path(gcode).read_text(errors="ignore")
    print("gcode: %s" % gcode)
    print("gcode bytes: %d capas: %d" % (os.path.getsize(str(gcode)), texto.count(";LAYER_CHANGE")))

    prisma = _prisma_60grados(kernel)
    reporte60 = check(prisma)
    if not reporte60["overhangs"]:
        raise SystemExit("el prisma de 60° no reportó overhang")
    overhang = max(reporte60["overhangs"], key=lambda item: item["area_mm2"])
    print(
        "overhang_60deg: detected angle_deg %.1f area_mm2 %.1f"
        % (overhang["angle_deg"], overhang["area_mm2"])
    )

    ok = (
        not reporte["overhangs"]
        and ";LAYER_CHANGE" in texto
        and abs(overhang["angle_deg"] - ANGULO_PRISMA) <= 0.1
        and abs(overhang["area_mm2"] - 25400.0) <= 254.0
    )
    print("M6 VEREDICTO: %s" % ("OK" if ok else "FALLA"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
