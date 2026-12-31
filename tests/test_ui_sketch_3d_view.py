# -*- coding: utf-8 -*-
"""Tests: la vista 3D acompaña al croquis y los cuadrantes se pueden elegir."""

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


class _WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _window(self):
        window = MainWindow(Document(name="vacio"), OccBackend())
        window.resize(1200, 700)
        self.addCleanup(window.close)
        return window


class CuadrantesVisiblesTest(_WindowCase):
    """Con documento vacío los cuadrantes de plano caen dentro de la pantalla."""

    def test_camara_sana_en_documento_vacio(self):
        window = self._window()
        window.start_plane_pick()
        self.assertGreater(window.viewport._parallel_scale, 10.0)

    def test_cuadrantes_dentro_de_la_pantalla(self):
        window = self._window()
        window.start_plane_pick()
        vp = window.viewport
        marcadores = vp.plane_markers()
        self.assertEqual(len(marcadores), 3)
        for marcador in marcadores:
            for x, y in marcador["corners"]:
                self.assertGreater(x, -200.0, marcador["name"])
                self.assertLess(x, vp.width + 200.0, marcador["name"])
                self.assertGreater(y, -200.0, marcador["name"])
                self.assertLess(y, vp.height + 200.0, marcador["name"])

    def test_cada_cuadrante_se_pickea(self):
        window = self._window()
        window.start_plane_pick()
        vp = window.viewport
        centro = (vp.width / 2.0, vp.height / 2.0)
        for marcador in vp.plane_markers():
            etiqueta = marcador["label"]
            esquina = max(
                marcador["corners"],
                key=lambda p: (p[0] - centro[0]) ** 2 + (p[1] - centro[1]) ** 2,
            )
            punto = (0.95 * esquina[0] + 0.05 * etiqueta[0], 0.95 * esquina[1] + 0.05 * etiqueta[1])
            self.assertEqual(vp.pick_plane(punto[0], punto[1]), marcador["name"])


class ViewportUsableTest(_WindowCase):
    """El panel de croquis no puede aplastar la vista 3D a una franja."""

    def test_viewport_con_ancho_usable(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        self.assertGreaterEqual(window.viewport.width, 300, "viewport aplastado")
        self.assertLessEqual(window.sketch_panel.minimumSizeHint().width(), 620)

    def test_cuadrantes_con_area_clicable(self):
        window = self._window()
        window.show()
        self.app.processEvents()
        window.start_plane_pick()
        for marcador in window.viewport.plane_markers():
            esquinas = marcador["corners"]
            ancho = max(p[0] for p in esquinas) - min(p[0] for p in esquinas)
            alto = max(p[1] for p in esquinas) - min(p[1] for p in esquinas)
            self.assertGreater(ancho * alto, 1200.0, marcador["name"])


class Vista3DConCroquisTest(_WindowCase):
    """Al crear un croquis la vista 3D sigue visible y mira la cara del plano."""

    def test_nuevo_croquis_no_oculta_la_vista_3d(self):
        window = self._window()
        window.new_sketch("XY")
        self.assertFalse(getattr(window, "_sketch_focus", False))
        self.assertFalse(window.viewport_widget.isHidden())

    def test_camara_queda_normal_al_plano(self):
        normales = {"XY": (0.0, 0.0, 1.0), "XZ": (0.0, 1.0, 0.0), "YZ": (1.0, 0.0, 0.0)}
        for plano, normal in normales.items():
            window = self._window()
            window.new_sketch(plano)
            vp = window.viewport
            vector = [vp._position[i] - vp._focal_point[i] for i in range(3)]
            largo = sum(c * c for c in vector) ** 0.5
            self.assertGreater(largo, 1.0)
            for eje in range(3):
                self.assertAlmostEqual(vector[eje] / largo, normal[eje], places=6, msg=plano)

    def test_croquis_grande_sigue_siendo_un_modo_explicito(self):
        window = self._window()
        self.assertTrue(window.set_sketch_focus(True))
        self.assertTrue(window.viewport_widget.isHidden())
        window.toggle_sketch_focus()
        self.assertFalse(window.viewport_widget.isHidden())


if __name__ == "__main__":
    unittest.main()
