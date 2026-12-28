# -*- coding: utf-8 -*-
"""Tests de M9: dibujo libre en el croquis (línea, polilínea, círculo, arco)."""

import math
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401 - registra los tipos del núcleo
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.sketch.entities import Circle  # noqa: E402
from hk3d.sketch.feature import sketch_profile  # noqa: E402
from hk3d.ui.sketcher import SketchPanel  # noqa: E402


class _PanelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.doc = Document(name="dibujo libre")
        self.sketch_feature = Feature(type="sketch", name="croquis", params={})
        self.doc.add_feature(self.sketch_feature)
        self.panel = SketchPanel(self.doc, self.sketch_feature.id)

    # helpers ---------------------------------------------------------------

    def _click(self, x, y):
        """Emite el clic del lienzo por la misma señal que usa el mouse."""
        self.panel.canvas.pointClicked.emit(float(x), float(y))

    def _world_per_px(self):
        canvas = self.panel.canvas
        x0, _ = canvas.world_to_pixel(0.0, 0.0)
        x1, _ = canvas.world_to_pixel(1.0, 0.0)
        return 1.0 / abs(x1 - x0)

    def _extrude(self, depth=10.0):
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
        return report[ext.id].shape


class LineaTest(_PanelTestCase):
    """S1 — la herramienta Línea crea una línea con dos clics."""

    def test_two_clicks_create_one_line(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(30.0, 0.0)
        self.assertEqual(len(self.panel.sketch.entities), 1)
        entidad = self.panel.sketch.entities[0]
        self.assertEqual(entidad.type if hasattr(entidad, "type") else type(entidad).__name__, "Line")
        ids = {p.id for p in self.panel.sketch.points}
        self.assertEqual({entidad.p1, entidad.p2} - ids, set())


class PolilineaTest(_PanelTestCase):
    """S2 — polilínea + cierre = contorno cerrado que se extruye."""

    def test_triangle_polyline_is_closed_and_extrudes(self):
        self.panel.set_tool("polyline")
        for punto in ((0.0, 0.0), (30.0, 0.0), (0.0, 40.0)):
            self._click(*punto)
        cierre = self.panel.close_polyline()
        self.assertIsNotNone(cierre)
        self.assertEqual(len(self.panel.sketch.entities), 3)

        self.panel.solve()
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        perfil = sketch_profile(self.doc, self.sketch_feature.id)
        self.assertEqual(len(perfil), 3)

        shape = self._extrude(10.0)
        # área del triángulo rectángulo 30×40 = 600 mm²; × 10 mm = 6000 mm³
        self.assertAlmostEqual(OccBackend().volume(shape), 6000.0, delta=0.01)

    def test_polyline_uses_shared_point_ids(self):
        self.panel.set_tool("polyline")
        for punto in ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0)):
            self._click(*punto)
        self.assertEqual(len(self.panel.sketch.points), 3)
        self.panel.close_polyline()
        # el cierre reutiliza el primer punto: siguen siendo 3 puntos
        self.assertEqual(len(self.panel.sketch.points), 3)


class CirculoYArcoTest(_PanelTestCase):
    """S3 — círculo por centro+radio y arco por 3 clics."""

    def test_circle_radius_is_the_click_distance(self):
        self.panel.set_tool("circle")
        self._click(0.0, 0.0)
        self._click(10.0, 0.0)
        circulos = [e for e in self.panel.sketch.entities if isinstance(e, Circle)]
        self.assertEqual(len(circulos), 1)
        self.assertAlmostEqual(float(circulos[0].radius), 10.0, delta=1e-9)

    def test_circle_profile_has_64_points_and_extrudes(self):
        self.panel.set_tool("circle")
        self._click(0.0, 0.0)
        self._click(10.0, 0.0)
        self.panel.solve()
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        perfil = sketch_profile(self.doc, self.sketch_feature.id)
        self.assertEqual(len(perfil), 64)
        shape = self._extrude(5.0)
        esperado = math.pi * 10.0 ** 2 * 5.0
        self.assertAlmostEqual(OccBackend().volume(shape), esperado, delta=esperado * 0.01)

    def test_arc_from_three_clicks(self):
        self.panel.set_tool("arc")
        self._click(0.0, 0.0)
        self._click(10.0, 0.0)
        self._click(0.0, 10.0)
        self.panel.solve()
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        arcos = [e for e in self.panel.sketch.entities if type(e).__name__ == "Arc"]
        self.assertEqual(len(arcos), 1)


class SnapYDeshacerTest(_PanelTestCase):
    """S4 — snap a puntos existentes y deshacer el último trazo."""

    def test_click_near_an_existing_point_reuses_it(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self.assertEqual(len(self.panel.sketch.points), 2)
        self.panel.set_tool("line")
        delta = self._world_per_px() * 5.0  # 5 px: dentro del radio de snap
        self._click(20.0 + delta, delta)
        self._click(20.0, 20.0)
        self.assertEqual(len(self.panel.sketch.points), 3)
        self.assertEqual(len(self.panel.sketch.entities), 2)

    def test_undo_last_removes_the_entity_and_orphan_points(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self.panel.set_tool("line")
        self._click(40.0, 0.0)
        self._click(60.0, 0.0)
        self.assertEqual(len(self.panel.sketch.entities), 2)
        self.assertEqual(len(self.panel.sketch.points), 4)
        self.panel.undo_last()
        self.assertEqual(len(self.panel.sketch.entities), 1)
        self.assertEqual(len(self.panel.sketch.points), 2)


if __name__ == "__main__":
    unittest.main()
