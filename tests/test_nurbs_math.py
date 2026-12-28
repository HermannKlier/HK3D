# -*- coding: utf-8 -*-
"""Tests de M12 (S4): evaluación de curva NURBS con puntos de control."""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.errors import Hk3dError  # noqa: E402
from hk3d.nurbs import nurbs_eval, nurbs_weights  # noqa: E402


class NurbsEvalTest(unittest.TestCase):
    """Curva NURBS racional por De Boor."""

    BEZIER = [(0.0, 0.0), (0.0, 10.0), (10.0, 10.0), (10.0, 0.0)]

    def test_bezier_cubica_punto_medio(self):
        x, y = nurbs_eval(self.BEZIER, 3, 0.5)
        self.assertAlmostEqual(x, 5.0, places=9)
        self.assertAlmostEqual(y, 7.5, places=9)

    def test_extremos_y_clamp(self):
        self.assertEqual(tuple(nurbs_eval(self.BEZIER, 3, 0.0)), (0.0, 0.0))
        self.assertEqual(tuple(nurbs_eval(self.BEZIER, 3, 1.0)), (10.0, 0.0))
        self.assertEqual(tuple(nurbs_eval(self.BEZIER, 3, -5.0)), (0.0, 0.0))
        self.assertEqual(tuple(nurbs_eval(self.BEZIER, 3, 7.0)), (10.0, 0.0))

    def test_grado_1_es_polilinea(self):
        x, y = nurbs_eval([(0.0, 0.0), (10.0, 10.0)], 1, 0.5)
        self.assertAlmostEqual(x, 5.0, places=9)
        self.assertAlmostEqual(y, 5.0, places=9)

    def test_pesos_racionales(self):
        x, y = nurbs_eval([(0.0, 0.0), (5.0, 10.0), (10.0, 0.0)], 2, 0.5, weights=[1.0, 2.0, 1.0])
        self.assertAlmostEqual(x, 5.0, places=9)
        self.assertAlmostEqual(y, 20.0 / 3.0, places=9)

    def test_puntos_3d(self):
        punto = nurbs_eval([(0.0, 0.0, 0.0), (10.0, 0.0, 20.0)], 1, 0.5)
        self.assertEqual(len(punto), 3)
        self.assertAlmostEqual(punto[2], 10.0, places=9)

    def test_grado_invalido(self):
        with self.assertRaises(Hk3dError):
            nurbs_eval(self.BEZIER, 0, 0.5)

    def test_pocos_puntos_de_control(self):
        with self.assertRaises(Hk3dError):
            nurbs_eval([(0.0, 0.0), (1.0, 1.0)], 3, 0.5)

    def test_pesos_de_longitud_distinta(self):
        with self.assertRaises(Hk3dError):
            nurbs_eval(self.BEZIER, 3, 0.5, weights=[1.0, 1.0])

    def test_nurbs_weights_publico(self):
        self.assertEqual(nurbs_weights([(0.0, 0.0), (1.0, 1.0)]), [1.0, 1.0])
        self.assertEqual(nurbs_weights([(0.0, 0.0), (1.0, 1.0)], [2.0, 3.0]), [2.0, 3.0])
        with self.assertRaises(Hk3dError):
            nurbs_weights([(0.0, 0.0), (1.0, 1.0)], [1.0])


if __name__ == "__main__":
    unittest.main()
