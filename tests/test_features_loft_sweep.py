# -*- coding: utf-8 -*-
"""Tests de M11: loft entre dos croquis y sweep de un perfil por un camino."""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402


def _croquis(lado, plane=None, nombre="croquis"):
    puntos = [(0, 0), (lado, 0), (lado, lado), (0, lado)]
    datos = {
        "points": [
            {"id": "p%d" % i, "x": x, "y": y, "fixed": (i == 0)}
            for i, (x, y) in enumerate(puntos)
        ],
        "entities": [
            {"id": "L%d" % i, "type": "line", "p1": "p%d" % i, "p2": "p%d" % ((i + 1) % 4)}
            for i in range(4)
        ],
        "constraints": [],
    }
    if plane is not None:
        datos["plane"] = plane
    return Feature(type="sketch", name=nombre, params=datos)


class LoftTest(unittest.TestCase):
    """Loft entre dos croquis en planos paralelos: tronco de pirámide."""

    def test_loft_between_two_squares(self):
        doc = Document(name="loft")
        seccion_a = doc.add_feature(_croquis(20.0, nombre="base 20x20"))
        plano_alto = {
            "name": "XY",
            "origin": [0.0, 0.0, 20.0],
            "normal": [0.0, 0.0, 1.0],
            "x_axis": [1.0, 0.0, 0.0],
        }
        seccion_b = doc.add_feature(_croquis(10.0, plane=plano_alto, nombre="tope 10x10"))
        loft = doc.add_feature(
            Feature(
                type="loft",
                name="loft",
                params={"solid": True},
                inputs=[Ref(seccion_a.id, "profile", "face"), Ref(seccion_b.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        volumen = kernel.volume(reporte[loft.id].shape)
        # Tronco de pirámide: h/3 · (A1 + A2 + sqrt(A1·A2)) con h=20, A1=400, A2=100
        esperado = 20.0 / 3.0 * (400.0 + 100.0 + 200.0)
        self.assertAlmostEqual(volumen, esperado, delta=esperado * 0.01)

    def test_loft_with_one_section_returns_no_shape(self):
        doc = Document(name="loft incompleto")
        seccion = doc.add_feature(_croquis(20.0))
        loft = doc.add_feature(
            Feature(
                type="loft",
                name="loft",
                params={},
                inputs=[Ref(seccion.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        self.assertIsNone(reporte[loft.id].shape)


class SweepTest(unittest.TestCase):
    """Sweep: un cuadrado 10×10 barrido 20 mm en Z = 2000 mm³."""

    def test_sweep_square_along_z(self):
        doc = Document(name="sweep")
        perfil = doc.add_feature(_croquis(10.0, nombre="perfil"))
        barrido = doc.add_feature(
            Feature(
                type="sweep",
                name="barrido",
                params={"path": [[0.0, 0.0, 0.0], [0.0, 0.0, 20.0]]},
                inputs=[Ref(perfil.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        self.assertAlmostEqual(kernel.volume(reporte[barrido.id].shape), 2000.0, delta=0.01)

    def test_sweep_without_path_returns_no_shape(self):
        doc = Document(name="sweep sin camino")
        perfil = doc.add_feature(_croquis(10.0, nombre="perfil"))
        barrido = doc.add_feature(
            Feature(
                type="sweep",
                name="barrido",
                params={"path": []},
                inputs=[Ref(perfil.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        self.assertIsNone(reporte[barrido.id].shape)


class RevolveEjeArbitrarioTest(unittest.TestCase):
    """Fix M11: el eje de revolución puede estar en cualquier punto."""

    def test_revolve_around_offset_axis(self):
        kernel = OccBackend()
        perfil = [(0.0, 0.0), (5.0, 0.0), (5.0, 20.0), (0.0, 20.0)]
        forma = kernel.revolve_profile(perfil, 360.0, (20.0, 20.0, 0.0), (0.0, 0.0, 1.0))
        self.assertAlmostEqual(kernel.volume(forma), 3.141592653589793 * 25.0 * 20.0, delta=0.5)
        centro = kernel.center_of_mass(forma)
        self.assertAlmostEqual(centro[0], 20.0, delta=1e-6)
        self.assertAlmostEqual(centro[1], 20.0, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
