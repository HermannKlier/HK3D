# -*- coding: utf-8 -*-
"""Tests de M10 rebanada 2: más herramientas, inferencia y edición del croquis."""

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
from hk3d.sketch.feature import sketch_profile  # noqa: E402
from hk3d.ui.sketcher import SketchPanel  # noqa: E402


class _PanelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.doc = Document(name="herramientas")
        self.sketch_feature = Feature(type="sketch", name="croquis", params={})
        self.doc.add_feature(self.sketch_feature)
        self.panel = SketchPanel(self.doc, self.sketch_feature.id)

    def _click(self, x, y):
        self.panel.canvas.pointClicked.emit(float(x), float(y))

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


class PuntoYPoligonoTest(_PanelTestCase):
    """S5 — punto y polígono regular."""

    def test_point_tool_adds_one_point_per_click(self):
        self.panel.set_tool("point")
        self._click(0.0, 0.0)
        self._click(10.0, 10.0)
        self.assertEqual(len(self.panel.sketch.points), 2)

    def test_hexagon_polygon_is_closed_and_extrudes(self):
        self.panel.set_tool("polygon")
        self.panel.sides = 6
        self._click(0.0, 0.0)
        self._click(10.0, 0.0)  # circundante R=10
        self.assertEqual(len(self.panel.sketch.points), 6)
        self.assertEqual(len(self.panel.sketch.entities), 6)
        perfil = None
        self.panel.solve()
        perfil = sketch_profile(self.doc, self.sketch_feature.id)
        self.assertEqual(len(perfil), 6)
        area_hexagono = 3.0 * math.sqrt(3.0) / 2.0 * 10.0 ** 2
        self.assertAlmostEqual(self._extrude_volume(5.0), area_hexagono * 5.0, delta=0.05)

    def test_triangle_polygon_has_three_sides(self):
        self.panel.set_tool("polygon")
        self.panel.sides = 3
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self.assertEqual(len(self.panel.sketch.entities), 3)


class Rectangulo3PuntosTest(_PanelTestCase):
    """S5 — rectángulo girado definido por 3 puntos."""

    def test_rect3_is_a_closed_rectangle(self):
        self.panel.set_tool("rect3")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self._click(0.0, 10.0)
        self.assertEqual(len(self.panel.sketch.entities), 4)
        self.assertEqual(len(self.panel.sketch.points), 4)
        self.assertAlmostEqual(self._extrude_volume(5.0), 20.0 * 10.0 * 5.0, delta=0.05)


class RanuraTest(_PanelTestCase):
    """S5 — ranura (slot) por dos centros y radio."""

    def test_slot_is_closed_and_extrudes(self):
        self.panel.set_tool("slot")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self._click(0.0, 5.0)
        self.panel.solve()
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        perfil = sketch_profile(self.doc, self.sketch_feature.id)
        self.assertGreaterEqual(len(perfil), 10)
        area_analitica = math.pi * 5.0 ** 2 + 2.0 * 5.0 * 20.0
        self.assertAlmostEqual(self._extrude_volume(4.0), area_analitica * 4.0,
                               delta=area_analitica * 4.0 * 0.05)


class InferenciaTest(_PanelTestCase):
    """S7 — horizontal/vertical inferidas al dibujar una línea."""

    def test_nearly_horizontal_line_gets_a_horizontal_constraint(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(30.0, 0.05)
        tipos = [c.get("type") for c in self.panel.sketch.constraints]
        self.assertIn("horizontal", tipos)

    def test_nearly_vertical_line_gets_a_vertical_constraint(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(0.05, 30.0)
        tipos = [c.get("type") for c in self.panel.sketch.constraints]
        self.assertIn("vertical", tipos)

    def test_diagonal_line_gets_no_inference(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(30.0, 20.0)
        self.assertEqual(self.panel.sketch.constraints, [])


class EdicionTest(_PanelTestCase):
    """S8 — desfase, espejo y recortar."""

    def test_offset_of_a_line_is_parallel(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self.panel.solve()
        linea = self.panel.sketch.entities[0]
        nueva = self.panel.offset_entity(linea.id, 5.0)
        self.assertIsNotNone(nueva)
        self.assertEqual(len(self.panel.sketch.entities), 2)
        puntos = self.panel.display_points()
        copia = [e for e in self.panel.sketch.entities if str(e.id) == str(nueva)][0]
        self.assertAlmostEqual(puntos[str(copia.p1)][1], 5.0, delta=1e-6)
        self.assertAlmostEqual(puntos[str(copia.p2)][1], 5.0, delta=1e-6)

    def test_mirror_across_the_x_axis(self):
        self.panel.set_tool("line")
        self._click(0.0, 10.0)
        self._click(20.0, 10.0)
        self.panel.solve()
        linea = self.panel.sketch.entities[0]
        nueva = self.panel.mirror_entity(linea.id, "x")
        self.assertIsNotNone(nueva)
        puntos = self.panel.display_points()
        copia = [e for e in self.panel.sketch.entities if str(e.id) == str(nueva)][0]
        self.assertAlmostEqual(puntos[str(copia.p1)][1], -10.0, delta=1e-6)
        self.assertAlmostEqual(puntos[str(copia.p2)][1], -10.0, delta=1e-6)

    def _cruz(self):
        a = self.panel.add_point(0.0, 0.0)
        b = self.panel.add_point(20.0, 0.0)
        c = self.panel.add_point(10.0, -5.0)
        d = self.panel.add_point(10.0, 5.0)
        horizontal = self.panel.add_line(a, b)
        vertical = self.panel.add_line(c, d)
        return horizontal, vertical

    def test_trim_cuts_the_line_at_the_crossing(self):
        horizontal, _vertical = self._cruz()
        self.panel.set_tool("trim")
        restantes = self.panel.trim_at(5.0, 0.0)  # mitad izquierda de la horizontal
        self.assertEqual(len(restantes), 1)
        puntos = self.panel.display_points()
        nueva = [e for e in self.panel.sketch.entities if str(e.id) == str(restantes[0])][0]
        xs = sorted([puntos[str(nueva.p1)][0], puntos[str(nueva.p2)][0]])
        self.assertAlmostEqual(xs[0], 10.0, delta=1e-6)
        self.assertAlmostEqual(xs[1], 20.0, delta=1e-6)
        ids = [str(e.id) for e in self.panel.sketch.entities]
        self.assertNotIn(str(horizontal), ids)

    def test_trim_without_crossing_deletes_the_line(self):
        a = self.panel.add_point(0.0, 0.0)
        b = self.panel.add_point(20.0, 0.0)
        self.panel.add_line(a, b)
        self.panel.set_tool("trim")
        restantes = self.panel.trim_at(10.0, 0.0)
        self.assertEqual(restantes, [])
        self.assertEqual(self.panel.sketch.entities, [])


if __name__ == "__main__":
    unittest.main()
