# -*- coding: utf-8 -*-
"""Tests de M10 rebanada 3: spline, elipse, cota desde la UI y huecos."""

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
from hk3d.sketch.feature import sketch_loops, sketch_profile  # noqa: E402
from hk3d.ui.sketcher import SketchPanel  # noqa: E402


class _PanelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.doc = Document(name="curvas")
        self.sketch_feature = Feature(type="sketch", name="croquis", params={})
        self.doc.add_feature(self.sketch_feature)
        self.panel = SketchPanel(self.doc, self.sketch_feature.id)

    def _click(self, x, y):
        self.panel.canvas.pointClicked.emit(float(x), float(y))

    def _doble(self):
        self.panel.canvas.doubleClicked.emit()

    def _extrude_volume(self, depth=5.0):
        self.panel.solve()
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        ext = Feature(
            type="extrude",
            name="extrude",
            params={"depth": float(depth)},
            inputs=[Ref(self.sketch_feature.id, "profile", "face")],
        )
        self.doc.add_feature(ext)
        report = recompute(self.doc, OccBackend())
        return OccBackend().volume(report[ext.id].shape)


class SplineTest(_PanelTestCase):
    """S6 — spline por clics, cerrada con doble clic, extruible."""

    def test_spline_tool_creates_a_closed_spline(self):
        self.panel.set_tool("spline")
        for punto in ((0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0)):
            self._click(*punto)
        self._doble()
        entidades = self.panel.sketch.entities
        self.assertEqual(len(entidades), 1)
        self.assertEqual(type(entidades[0]).__name__, "Spline")
        self.assertTrue(entidades[0].closed)

    def test_closed_spline_profile_is_sampled_and_extrudes(self):
        self.panel.set_tool("spline")
        for punto in ((0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0)):
            self._click(*punto)
        self._doble()
        self.panel.solve()
        perfil = sketch_profile(self.doc, self.sketch_feature.id)
        self.assertGreaterEqual(len(perfil), 24)
        volumen = self._extrude_volume(5.0)
        self.assertGreater(volumen, 1000.0)   # > 50 % del cuadrado 20×20×5=2000
        self.assertLess(volumen, 3000.0)


class ElipseTest(_PanelTestCase):
    """S6 — elipse por centro, semieje mayor y semieje menor."""

    def test_ellipse_creates_closed_spline_of_8_points(self):
        self.panel.set_tool("ellipse")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self._click(0.0, 10.0)
        entidades = self.panel.sketch.entities
        self.assertEqual(len(entidades), 1)
        self.assertEqual(type(entidades[0]).__name__, "Spline")
        self.assertEqual(len(entidades[0].points), 8)

    def test_ellipse_extrudes_close_to_pi_ab(self):
        self.panel.set_tool("ellipse")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self._click(0.0, 10.0)
        volumen = self._extrude_volume(5.0)
        esperado = math.pi * 20.0 * 10.0 * 5.0
        self.assertAlmostEqual(volumen, esperado, delta=esperado * 0.05)


class HuecoTest(_PanelTestCase):
    """S3b — contorno exterior + círculo interior = extrusión con hueco."""

    def test_square_with_circle_hole_extrudes(self):
        self.panel.set_tool("polyline")
        for punto in ((0.0, 0.0), (40.0, 0.0), (40.0, 40.0), (0.0, 40.0)):
            self._click(*punto)
        self.panel.close_polyline()
        self.panel.set_tool("circle")
        self._click(20.0, 20.0)
        self._click(30.0, 20.0)  # radio 10
        self.panel.solve()
        loops = sketch_loops(self.doc, self.sketch_feature.id)
        self.assertGreaterEqual(len(loops), 2)
        volumen = self._extrude_volume(10.0)
        esperado = (40.0 * 40.0 - math.pi * 10.0 ** 2) * 10.0
        self.assertAlmostEqual(volumen, esperado, delta=esperado * 0.01)


class CotaDesdeLaUITest(_PanelTestCase):
    """S4b — campo de cota del panel aplica la medida al último trazo."""

    def test_dimension_field_sets_the_line_length(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(13.0, 0.0)
        self.panel.dimension_field.setText("25")
        self.panel.apply_dimension_button.click()
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        entidad = self.panel.sketch.entities[0]
        puntos = self.panel.display_points()
        x1, y1 = puntos[str(entidad.p1)]
        x2, y2 = puntos[str(entidad.p2)]
        self.assertAlmostEqual(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 25.0, delta=1e-9)

    def test_invalid_dimension_text_does_nothing(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(13.0, 0.0)
        self.panel.dimension_field.setText("abc")
        self.assertIsNone(self.panel._apply_dimension_field())


if __name__ == "__main__":
    unittest.main()
