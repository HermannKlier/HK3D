# -*- coding: utf-8 -*-
"""Tests de M13b: las `Arc` entran en el contorno cerrado (croquis redondeado)."""

import math
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.sketch.entities import arc_points  # noqa: E402

AREA_REDONDEADA = 400.0 - (25.0 - math.pi * 25.0 / 4.0)  # 394.634954 mm²
VOLUMEN_REDONDEADO = AREA_REDONDEADA * 10.0  # 3946.34954 mm³


def _params_cuadrado(radio=None):
    """Cuadrado 20x20 con 4 líneas por vértices compartidos (p0..p3)."""
    puntos = [
        {"id": "p0", "x": 0.0, "y": 0.0, "fixed": True},
        {"id": "p1", "x": 20.0, "y": 0.0},
        {"id": "p2", "x": 20.0, "y": 20.0},
        {"id": "p3", "x": 0.0, "y": 20.0},
    ]
    entidades = [
        {"kind": "line", "id": "L1", "p1": "p0", "p2": "p1"},
        {"kind": "line", "id": "L2", "p1": "p1", "p2": "p2"},
        {"kind": "line", "id": "L3", "p1": "p2", "p2": "p3"},
        {"kind": "line", "id": "L4", "p1": "p3", "p2": "p0"},
    ]
    datos = {"points": puntos, "entities": entidades, "constraints": []}
    if radio is None:
        return datos
    # Redondeo r en la esquina p0 (entre L4 y L1): tangentes (0, r) y (r, 0),
    # centro (r, r), arco CCW de (0, r) a (r, 0).
    r = float(radio)
    datos["points"] = puntos + [
        {"id": "tc", "x": r, "y": r},
        {"id": "ta", "x": r, "y": 0.0},
        {"id": "tb", "x": 0.0, "y": r},
    ]
    datos["entities"] = [
        {"kind": "line", "id": "L1", "p1": "ta", "p2": "p1"},
        {"kind": "line", "id": "L2", "p1": "p1", "p2": "p2"},
        {"kind": "line", "id": "L3", "p1": "p2", "p2": "p3"},
        {"kind": "line", "id": "L4", "p1": "p3", "p2": "tb"},
        {"kind": "arc", "id": "A1", "center": "tc", "start": "tb", "end": "ta"},
    ]
    return datos


def _poligono_area(loop):
    total = 0.0
    cantidad = len(loop)
    for i in range(cantidad):
        x1, y1 = loop[i]
        x2, y2 = loop[(i + 1) % cantidad]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


class ArcPointsTest(unittest.TestCase):
    """Muestreo CCW de un arco por centro, inicio y fin."""

    def test_arco_de_cuarto_de_circulo(self):
        puntos = arc_points((5.0, 5.0), (0.0, 5.0), (5.0, 0.0), samples=8)
        self.assertEqual(len(puntos), 9)
        self.assertAlmostEqual(puntos[0][0], 0.0, places=9)
        self.assertAlmostEqual(puntos[0][1], 5.0, places=9)
        self.assertAlmostEqual(puntos[-1][0], 5.0, places=9)
        self.assertAlmostEqual(puntos[-1][1], 0.0, places=9)
        for x, y in puntos:
            self.assertAlmostEqual(math.hypot(x - 5.0, y - 5.0), 5.0, places=6)

    def test_arco_completo_si_inicio_igual_a_fin(self):
        puntos = arc_points((0.0, 0.0), (10.0, 0.0), (10.0, 0.0), samples=4)
        self.assertEqual(len(puntos), 5)
        self.assertAlmostEqual(puntos[2][0], -10.0, places=6)


class ContornoRedondeadoTest(unittest.TestCase):
    """closed_loops y extrusión de un croquis con arco de redondeo."""

    def _doc(self, radio):
        doc = Document(name="croquis-redondeado")
        croquis = doc.add_feature(
            Feature(type="sketch", name="cuadrado redondeado", params=_params_cuadrado(radio))
        )
        return doc, croquis

    def test_cuadrado_sin_redondeo_no_cambia(self):
        doc, croquis = self._doc(None)
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        perfil = reporte[croquis.id].shape
        self.assertAlmostEqual(_poligono_area(perfil), 400.0, delta=0.01)

    def test_contorno_redondeado_tiene_area_exacta(self):
        doc, croquis = self._doc(5.0)
        reporte = recompute(doc, OccBackend())
        perfil = reporte[croquis.id].shape
        self.assertAlmostEqual(_poligono_area(perfil), AREA_REDONDEADA, delta=0.05)

    def test_extrusion_del_perfil_redondeado(self):
        doc, croquis = self._doc(5.0)
        ext = doc.add_feature(
            Feature(
                type="extrude",
                name="ext",
                params={"depth": 10.0},
                inputs=[Ref(croquis.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[ext.id].shape
        self.assertAlmostEqual(kernel.volume(forma), VOLUMEN_REDONDEADO, delta=VOLUMEN_REDONDEADO * 0.002)


if __name__ == "__main__":
    unittest.main()
