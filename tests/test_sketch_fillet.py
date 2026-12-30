# -*- coding: utf-8 -*-
"""Tests de M13 (S2): redondeo (fillet) entre dos líneas de un croquis."""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.errors import Hk3dError  # noqa: E402
from hk3d.sketch.entities import Line  # noqa: E402
from hk3d.sketch.fillet import fillet_corner  # noqa: E402


class FilletCornerTest(unittest.TestCase):
    """Redondeo de una esquina formada por dos líneas que comparten vértice."""

    def setUp(self):
        # Esquina inferior izquierda de un cuadrado 20x20: V = (0, 0).
        self.points = {"v": (0.0, 0.0), "a": (20.0, 0.0), "b": (0.0, 20.0)}
        self.line_a = Line("L1", "v", "a")
        self.line_b = Line("L2", "v", "b")

    def test_esquina_recta_radio_5(self):
        resultado = fillet_corner(self.points, self.line_a, self.line_b, 5.0)
        self.assertAlmostEqual(resultado["distance"], 5.0, places=9)
        self.assertAlmostEqual(resultado["tangent_a"][0], 5.0, places=9)
        self.assertAlmostEqual(resultado["tangent_a"][1], 0.0, places=9)
        self.assertAlmostEqual(resultado["tangent_b"][0], 0.0, places=9)
        self.assertAlmostEqual(resultado["tangent_b"][1], 5.0, places=9)
        self.assertAlmostEqual(resultado["center"][0], 5.0, places=9)
        self.assertAlmostEqual(resultado["center"][1], 5.0, places=9)
        # Contrato S2: los extremos recortados son los puntos de tangencia.
        self.assertEqual(resultado["trimmed_a"], resultado["tangent_a"])
        self.assertEqual(resultado["trimmed_b"], resultado["tangent_b"])

    def test_lineas_con_vertice_compartido_en_otro_orden(self):
        resultado = fillet_corner(self.points, Line("L1", "a", "v"), Line("L2", "b", "v"), 2.0)
        self.assertAlmostEqual(resultado["distance"], 2.0, places=9)
        self.assertAlmostEqual(resultado["center"][0], 2.0, places=9)
        self.assertAlmostEqual(resultado["center"][1], 2.0, places=9)

    def test_radio_invalido(self):
        with self.assertRaises(Hk3dError) as contexto:
            fillet_corner(self.points, self.line_a, self.line_b, 0.0)
        self.assertIn("radio", str(contexto.exception))

    def test_radio_demasiado_grande(self):
        with self.assertRaises(Hk3dError) as contexto:
            fillet_corner(self.points, self.line_a, self.line_b, 25.0)
        self.assertIn("radio", str(contexto.exception))

    def test_lineas_sin_vertice_comun(self):
        puntos = {"v": (0.0, 0.0), "a": (20.0, 0.0), "c": (5.0, 5.0), "d": (10.0, 20.0)}
        with self.assertRaises(Hk3dError):
            fillet_corner(puntos, Line("L1", "v", "a"), Line("L2", "c", "d"), 2.0)

    def test_lineas_colineales(self):
        puntos = {"v": (0.0, 0.0), "a": (20.0, 0.0), "b": (30.0, 0.0)}
        with self.assertRaises(Hk3dError):
            fillet_corner(puntos, Line("L1", "v", "a"), Line("L2", "v", "b"), 2.0)


if __name__ == "__main__":
    unittest.main()
