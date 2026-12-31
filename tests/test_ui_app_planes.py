# -*- coding: utf-8 -*-
"""Tests de M13 (S5): elegir plano de croquis y cubo de vistas en MainWindow."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6 import QtWidgets  # noqa: E402

import hk3d.features  # noqa: E402,F401
from hk3d.core.model import Document  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.ui.app import MainWindow  # noqa: E402


class AppPlanePickTest(unittest.TestCase):
    """S5: modo elegir plano y cubo de vistas integrados en la ventana."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _window(self):
        window = MainWindow(Document(name="planos"), OccBackend())
        window.resize(900, 600)
        return window

    def test_start_plane_pick_muestra_cuadrantes(self):
        window = self._window()
        self.assertFalse(window.viewport.plane_markers_visible())
        window.start_plane_pick()
        self.assertTrue(window.plane_pick_mode)
        self.assertTrue(window.viewport.plane_markers_visible())
        self.assertEqual(len(window.viewport.plane_markers()), 3)

    def test_cuadrantes_de_plano_caen_dentro_de_la_pantalla(self):
        window = self._window()
        window.start_plane_pick()
        vp = window.viewport
        self.assertGreater(vp._parallel_scale, 10.0)
        for marcador in vp.plane_markers():
            for x, y in marcador["corners"]:
                self.assertGreater(x, -200.0, marcador["name"])
                self.assertLess(x, vp.width + 200.0, marcador["name"])
                self.assertGreater(y, -200.0, marcador["name"])
                self.assertLess(y, vp.height + 200.0, marcador["name"])

    def test_elegir_plano_crea_el_croquis_y_apaga_los_marcadores(self):
        window = self._window()
        window.start_plane_pick()
        window.viewport_widget.planePicked.emit("XZ")
        self.assertFalse(window.plane_pick_mode)
        self.assertFalse(window.viewport.plane_markers_visible())
        feature = window.document.features[window.active_sketch_id]
        self.assertEqual(feature.type, "sketch")
        self.assertEqual(feature.params["plane"]["name"], "XZ")

    def test_plano_ignorado_fuera_del_modo(self):
        window = self._window()
        antes = len(window.document.features)
        window.viewport_widget.planePicked.emit("XY")
        self.assertEqual(len(window.document.features), antes)

    def test_cubo_de_vistas_cambia_la_vista(self):
        window = self._window()
        window.viewport.set_camera(
            position=(300.0, 300.0, 300.0),
            focal_point=(0.0, 0.0, 0.0),
            up=(0.0, 0.0, 1.0),
            parallel_scale=120.0,
        )
        widget = window.viewport_widget
        cara = [c for c in widget.viewport.view_cube_faces() if c["name"] == "superior"][0]
        centro = cara["center"]
        nombre = widget.viewport.pick_view_cube(centro[0], centro[1])
        self.assertEqual(nombre, "superior")
        widget.viewport.set_view(nombre)
        widget.viewChanged.emit(nombre)
        self.assertIn("superior", window.statusBar().currentMessage())
        pos = window.viewport._position
        foco = window.viewport._focal_point
        self.assertGreater(pos[2], foco[2])
        self.assertAlmostEqual(pos[0], foco[0], places=6)
        self.assertAlmostEqual(pos[1], foco[1], places=6)
        self.assertEqual(len(cara["polygon"]), 4)


if __name__ == "__main__":
    unittest.main()
