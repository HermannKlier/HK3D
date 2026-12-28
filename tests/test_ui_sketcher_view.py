# -*- coding: utf-8 -*-
"""Bug: la vista del croquis explotaba con 1-2 puntos (auto-ajuste degenerado)."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.ui.sketcher import SketchPanel  # noqa: E402


class VistaEstableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.doc = Document(name="vista")
        self.sketch_feature = Feature(type="sketch", name="croquis", params={})
        self.doc.add_feature(self.sketch_feature)
        self.panel = SketchPanel(self.doc, self.sketch_feature.id)
        self.canvas = self.panel.canvas
        self.canvas.resize(320, 240)

    def _span(self):
        x0, _ = self.canvas.pixel_to_world(0.0, 0.0)
        x1, _ = self.canvas.pixel_to_world(float(self.canvas.width()), 0.0)
        return abs(x1 - x0)

    def test_empty_sketch_has_a_sane_view(self):
        # La vista mínima es de 100 mm de lado: con el aspecto 4:3 el ancho visible
        # queda entre 100 y 200 mm (nunca microscópico ni gigante).
        self.assertGreater(self._span(), 90.0)
        self.assertLess(self._span(), 220.0)

    def test_one_point_does_not_blow_up_the_scale(self):
        self.panel.set_tool("polyline")
        self.canvas.pointClicked.emit(5.0, 5.0)
        self.assertGreater(self._span(), 10.0)
        self.assertLess(self._span(), 1000.0)

    def test_two_nearly_equal_points_keep_a_sane_scale(self):
        self.panel.set_tool("polyline")
        self.canvas.pointClicked.emit(0.0, 0.0)
        self.canvas.pointClicked.emit(1e-5, 1e-5)
        self.assertGreater(self._span(), 10.0)
        self.assertLess(self._span(), 1000.0)

    def test_mouse_clicks_map_to_reasonable_millimetres(self):
        """Simula el mouse real: dos clics en píxeles → puntos a distancia razonable."""
        from PySide6 import QtCore, QtTest

        self.panel.set_tool("polyline")
        self.canvas.resize(320, 240)
        QtTest.QTest.mouseClick(self.canvas, QtCore.Qt.LeftButton,
                                pos=QtCore.QPoint(100, 120))
        QtTest.QTest.mouseClick(self.canvas, QtCore.Qt.LeftButton,
                                pos=QtCore.QPoint(200, 120))
        puntos = self.panel.sketch.points
        self.assertEqual(len(puntos), 2)
        dx = abs(float(puntos[1].x) - float(puntos[0].x))
        # 100 px de separación con la vista de ~100 mm: decenas de mm, no millones
        self.assertGreater(dx, 1.0)
        self.assertLess(dx, 500.0)

    def test_view_grows_when_the_sketch_is_big(self):
        self.panel.set_tool("polyline")
        self.canvas.pointClicked.emit(0.0, 0.0)
        self.canvas.pointClicked.emit(500.0, 0.0)
        self.assertGreater(self._span(), 400.0)


if __name__ == "__main__":
    unittest.main()
