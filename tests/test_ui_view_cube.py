# -*- coding: utf-8 -*-
"""Tests de M13 (S4): cubo de vistas del viewport 3D."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.model import Document  # noqa: E402
from hk3d.ui.viewport import Viewport  # noqa: E402

NOMBRES = {"superior", "inferior", "frontal", "posterior", "derecha", "izquierda"}


class ViewCubeTest(unittest.TestCase):
    """S4: caras del cubo de vistas, pick y `set_view`."""

    def setUp(self):
        self.viewport = Viewport(Document(name="cubo"), width=800, height=600)
        self.viewport.set_camera(
            position=(300.0, 300.0, 300.0),
            focal_point=(0.0, 0.0, 0.0),
            up=(0.0, 0.0, 1.0),
            parallel_scale=120.0,
        )

    def test_caras_visibles_arriba_a_la_derecha(self):
        caras = self.viewport.view_cube_faces()
        self.assertTrue(caras, "el cubo de vistas siempre muestra al menos una cara")
        for cara in caras:
            self.assertIn(cara["name"], NOMBRES)
            self.assertEqual(len(cara["polygon"]), 4)
            xs = [p[0] for p in cara["polygon"]]
            ys = [p[1] for p in cara["polygon"]]
            self.assertGreater(min(xs), 600.0)
            self.assertLess(max(ys), 120.0)

    def test_pick_view_cube_en_el_centro_de_cada_cara(self):
        for cara in self.viewport.view_cube_faces():
            xs = [p[0] for p in cara["polygon"]]
            ys = [p[1] for p in cara["polygon"]]
            centro = (sum(xs) / 4.0, sum(ys) / 4.0)
            self.assertEqual(self.viewport.pick_view_cube(centro[0], centro[1]), cara["name"])

    def test_set_view_orienta_la_camara(self):
        normales = {
            "superior": (0.0, 0.0, 1.0),
            "inferior": (0.0, 0.0, -1.0),
            "frontal": (0.0, -1.0, 0.0),
            "posterior": (0.0, 1.0, 0.0),
            "derecha": (1.0, 0.0, 0.0),
            "izquierda": (-1.0, 0.0, 0.0),
        }
        for nombre, normal in normales.items():
            self.assertEqual(self.viewport.set_view(nombre), nombre)
            pos = self.viewport._position
            foco = self.viewport._focal_point
            vector = (pos[0] - foco[0], pos[1] - foco[1], pos[2] - foco[2])
            largo = sum(c * c for c in vector) ** 0.5
            for eje in range(3):
                self.assertAlmostEqual(vector[eje] / largo, normal[eje], places=6, msg=nombre)

    def test_vista_superior_muestra_la_cara_superior(self):
        self.viewport.set_view("superior")
        caras = [c for c in self.viewport.view_cube_faces() if c["name"] == "superior"]
        self.assertEqual(len(caras), 1)
        xs = [p[0] for p in caras[0]["polygon"]]
        ys = [p[1] for p in caras[0]["polygon"]]
        centro = (sum(xs) / 4.0, sum(ys) / 4.0)
        self.assertEqual(self.viewport.pick_view_cube(centro[0], centro[1]), "superior")

    def test_vista_desconocida(self):
        with self.assertRaises(ValueError):
            self.viewport.set_view("diagonal")


if __name__ == "__main__":
    unittest.main()
