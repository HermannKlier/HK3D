# -*- coding: utf-8 -*-
"""Tests de M12 (S4): entidad NURBS con puntos de control dentro del croquis."""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.sketch.entities import Sketch  # noqa: E402

DATOS = {
    "points": [
        {"id": "p0", "x": 0.0, "y": 0.0, "fixed": True},
        {"id": "p1", "x": 20.0, "y": 5.0},
        {"id": "p2", "x": 20.0, "y": 20.0},
        {"id": "p3", "x": 0.0, "y": 15.0},
    ],
    "entities": [
        {
            "id": "N1",
            "kind": "nurbs",
            "control_points": ["p0", "p1", "p2", "p3"],
            "degree": 3,
            "weights": [1.0, 1.0, 1.0, 1.0],
            "closed": True,
        }
    ],
    "constraints": [],
}


class CroquisNurbsTest(unittest.TestCase):
    """Entidad `nurbs` del croquis y su contorno."""

    def test_recompute_da_contorno_cerrado_con_area(self):
        doc = Document(name="croquis-nurbs")
        croquis = doc.add_feature(Feature(type="sketch", name="nurbs cerrada", params=DATOS))
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        perfil = reporte[croquis.id].shape
        self.assertIsInstance(perfil, list)
        self.assertGreaterEqual(len(perfil), 16)
        cara = kernel.make_face([perfil])
        self.assertGreater(kernel.area(cara), 50.0)
        self.assertTrue(kernel.validate(cara))

    def test_entidad_nurbs_sobrevive_roundtrip(self):
        sketch = Sketch.from_dict(DATOS)
        serializado = sketch.to_dict()
        entidad = serializado["entities"][0]
        self.assertEqual(entidad["kind"], "nurbs")
        self.assertEqual(entidad["control_points"], ["p0", "p1", "p2", "p3"])
        self.assertEqual(entidad["degree"], 3)
        reconstruido = Sketch.from_dict(serializado)
        self.assertEqual(reconstruido.entities[0].control_points, ["p0", "p1", "p2", "p3"])
        self.assertTrue(reconstruido.entities[0].closed)


if __name__ == "__main__":
    unittest.main()
