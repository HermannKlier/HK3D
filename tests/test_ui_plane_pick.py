# -*- coding: utf-8 -*-
"""Tests de M13 (S3): cuadrantes XY/XZ/YZ seleccionables en el viewport 3D."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.model import Document  # noqa: E402
from hk3d.ui.viewport import Viewport  # noqa: E402


class PlanePickTest(unittest.TestCase):
    """S3: marcadores de plano y `pick_plane` sobre los cuadrantes."""

    def setUp(self):
        self.viewport = Viewport(Document(name="planos"), width=800, height=600)
        self.viewport.set_camera(
            position=(300.0, 300.0, 300.0),
            focal_point=(0.0, 0.0, 0.0),
            up=(0.0, 0.0, 1.0),
            parallel_scale=120.0,
        )
        self.viewport.set_plane_markers(True)

    def test_tres_cuadrantes_con_cuatro_esquinas_y_etiqueta(self):
        marcadores = self.viewport.plane_markers()
        self.assertEqual([m["name"] for m in marcadores], ["XY", "XZ", "YZ"])
        for marcador in marcadores:
            self.assertEqual(len(marcador["corners"]), 4)
            self.assertEqual(len(marcador["label"]), 2)
            xs = [p[0] for p in marcador["corners"]]
            ys = [p[1] for p in marcador["corners"]]
            self.assertEqual(len(marcador["center"]), 2)
            self.assertAlmostEqual(marcador["center"][0], sum(xs) / 4.0, places=6)
            self.assertAlmostEqual(marcador["center"][1], sum(ys) / 4.0, places=6)
            # La etiqueta cae dentro del cuadrante (sector exterior).
            self.assertGreaterEqual(marcador["label"][0], min(xs) - 1e-6)
            self.assertLessEqual(marcador["label"][0], max(xs) + 1e-6)
            self.assertGreaterEqual(marcador["label"][1], min(ys) - 1e-6)
            self.assertLessEqual(marcador["label"][1], max(ys) + 1e-6)

    def test_cada_cuadrante_se_pickea_en_su_region(self):
        # Los tres cuadrantes se tocan en el origen proyectado: se elige el
        # vértice más alejado del centro de la pantalla (sector exclusivo).
        centro = (self.viewport.width / 2.0, self.viewport.height / 2.0)
        for marcador in self.viewport.plane_markers():
            etiqueta = marcador["label"]
            esquina = max(
                marcador["corners"],
                key=lambda p: (p[0] - centro[0]) ** 2 + (p[1] - centro[1]) ** 2,
            )
            punto = (0.7 * esquina[0] + 0.3 * etiqueta[0], 0.7 * esquina[1] + 0.3 * etiqueta[1])
            self.assertEqual(self.viewport.pick_plane(punto[0], punto[1]), marcador["name"])

    def test_pixel_lejos_no_es_ningun_plano(self):
        self.assertIsNone(self.viewport.pick_plane(4.0, 4.0))

    def test_sin_marcadores_no_hay_planos(self):
        self.viewport.set_plane_markers(False)
        self.assertEqual(self.viewport.plane_markers(), [])
        self.assertIsNone(self.viewport.pick_plane(400.0, 300.0))


if __name__ == "__main__":
    unittest.main()
