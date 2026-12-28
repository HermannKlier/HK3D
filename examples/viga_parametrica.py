#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M3 / S6: viga de M1 (254 x 25.4 x 25.4 mm, acero A36) modelada con HK3D.

El documento se arma 100 % con el grafo de features (sin FreeCAD):
1. croquis `"sketch"` con el cuadrado 25.4 x 25.4 restringido (4 líneas,
   4 coincidencias, 2 horizontales, 2 verticales y 2 distancias expresadas como
   dimensiones `B` y `H`);
2. `"extrude"` del perfil una longitud `L` (254 mm).

Después recomputa, exporta el sólido a STEP y lo reimporta validado
(`hk3d/kernel/step.py`, S5).

Uso (desde HK3D):
    .venv/bin/python examples/viga_parametrica.py

Salida esperada (código 0):
    vol_mm3 163870.6
    step_roundtrip ok

Depende de: hk3d/features/*, hk3d/sketch/*, hk3d/kernel/{step,occ}.py y
hk3d/core/{graph,model}.py.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
import hk3d.features  # noqa: E402,F401  (registra croquis y las 9 features)
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.kernel.step import export_step  # noqa: E402
from hk3d.sketch.entities import Line, Point, Sketch  # noqa: E402

#: Material de referencia de la viga M1 (acero estructural).
MATERIAL = "A36"
#: Volumen esperado de la viga 254 x 25.4 x 25.4 mm (mm³).
EXPECTED_VOLUME_MM3 = 254.0 * 25.4 * 25.4
#: Tolerancia de volumen del criterio S6 (mm³).
VOLUME_TOL_MM3 = 0.1


def beam_sketch(width=25.4, height=25.4):
    """Croquis del cuadrado `width` x `height` totalmente restringido.

    Las dos distancias se expresan como dimensiones de primer nivel (`B` y `H`)
    de la feature, que el núcleo evalúa contra `Document.parameters`.
    """
    points = [
        Point(id="p0", x=0.0, y=0.0, fixed=True),
        Point(id="p1", x=width + 0.4, y=0.5),
        Point(id="p2", x=width + 0.6, y=-0.4),
        Point(id="p3", x=width + 0.3, y=height + 0.4),
        Point(id="p4", x=width - 0.4, y=height + 0.5),
        Point(id="p5", x=-0.3, y=height + 0.6),
        Point(id="p6", x=0.4, y=height - 0.5),
        Point(id="p7", x=-0.5, y=0.3),
    ]
    entities = [
        Line(id="L1", p1="p0", p2="p1"),
        Line(id="L2", p1="p2", p2="p3"),
        Line(id="L3", p1="p4", p2="p5"),
        Line(id="L4", p1="p6", p2="p7"),
    ]
    constraints = [
        {"id": "c1", "type": "coincident", "points": ["p1", "p2"]},
        {"id": "c2", "type": "coincident", "points": ["p3", "p4"]},
        {"id": "c3", "type": "coincident", "points": ["p5", "p6"]},
        {"id": "c4", "type": "coincident", "points": ["p7", "p0"]},
        {"id": "c5", "type": "horizontal", "points": ["p0", "p1"]},
        {"id": "c6", "type": "horizontal", "points": ["p4", "p5"]},
        {"id": "c7", "type": "vertical", "points": ["p2", "p3"]},
        {"id": "c8", "type": "vertical", "points": ["p6", "p7"]},
        {"id": "c9", "type": "distance", "points": ["p0", "p1"], "value": "B"},
        {"id": "c10", "type": "distance", "points": ["p2", "p3"], "value": "H"},
    ]
    sketch = Sketch(points=points, entities=entities, constraints=constraints)
    return dict(sketch.to_dict(), B="B", H="H")


def build_viga_document(length=254.0, width=25.4, height=25.4):
    """Documento de la viga M1: croquis restringido + `extrude` de `length`.

    Devuelve `(doc, sketch_feature, extrude_feature)`. Los parámetros del
    documento son `L` (largo), `B` (base) y `H` (altura), en mm.
    """
    doc = Document(
        name="viga M1 (%s)" % MATERIAL,
        parameters={"L": float(length), "B": float(width), "H": float(height)},
    )
    sketch = doc.add_feature(
        Feature(
            type="sketch",
            name="Croquis %gx%g" % (width, height),
            params=beam_sketch(width, height),
        )
    )
    extrude = doc.add_feature(
        Feature(
            type="extrude",
            name="Viga %g mm" % (length,),
            params={"depth": "L"},
            inputs=[Ref(sketch.id, "profile", "face")],
        )
    )
    return doc, sketch, extrude


def main():
    """Recomputa la viga, exporta STEP, valida el reimport y reporta."""
    kernel = OccBackend()
    doc, sketch_feature, extrude_feature = build_viga_document()
    report = recompute(doc, kernel)
    shape = report[extrude_feature.id].shape
    volume = kernel.volume(shape)

    with tempfile.TemporaryDirectory(prefix="hk3d-viga-") as tmp:
        path = os.path.join(tmp, "viga_parametrica.step")
        reimported = export_step(shape, path, kernel=kernel)
        reimported_volume = kernel.volume(reimported)

    print("viga M1 %s: L=%g B=%g H=%g mm" % (
        MATERIAL, doc.parameters["L"], doc.parameters["B"], doc.parameters["H"]
    ))
    print("croquis dof %d converged %s" % (
        report[sketch_feature.id].meta["dof"],
        report[sketch_feature.id].meta["converged"],
    ))
    print("vol_mm3 %.1f" % volume)
    print("step_roundtrip ok (reimport %.3f mm3)" % reimported_volume)

    ok = abs(volume - EXPECTED_VOLUME_MM3) <= VOLUME_TOL_MM3
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
