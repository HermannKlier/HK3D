# -*- coding: utf-8 -*-
"""Tests de M10 (croquis estilo SolidWorks) — rebanada 1: UX núcleo."""

import math
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.ui.sketcher import SketchPanel  # noqa: E402


class _PanelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.doc = Document(name="croquis pro")
        self.sketch_feature = Feature(type="sketch", name="croquis", params={})
        self.doc.add_feature(self.sketch_feature)
        self.panel = SketchPanel(self.doc, self.sketch_feature.id)

    def _click(self, x, y):
        self.panel.canvas.pointClicked.emit(float(x), float(y))

    def _linea(self, x0, y0, x1, y1):
        self.panel.set_tool("line")
        self._click(x0, y0)
        self._click(x1, y1)


class GrillaTest(_PanelTestCase):
    """S1 — grilla con paso 'lindo' (1/2/5 × 10^k)."""

    def test_grid_step_is_a_nice_number(self):
        self._linea(0.0, 0.0, 200.0, 0.0)
        paso = self.panel.canvas.grid_step()
        self.assertGreater(paso, 0.0)
        exponente = math.floor(math.log10(paso))
        mantisa = paso / (10.0 ** exponente)
        self.assertIn(round(mantisa, 6), (1.0, 2.0, 5.0, 10.0))

    def test_canvas_paints_offscreen(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        imagen = self.panel.canvas.grab()
        self.assertFalse(imagen.isNull())


class PreviewTest(_PanelTestCase):
    """S2 — preview en vivo (rubber band) según herramienta pendiente."""

    def test_line_preview_follows_the_cursor(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self.panel.set_hover(10.0, 5.0)
        items = self.panel.preview_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["kind"], "line")
        self.assertEqual(tuple(items[0]["p1"]), (0.0, 0.0))
        self.assertEqual(tuple(items[0]["p2"]), (10.0, 5.0))

    def test_circle_preview_radius_is_cursor_distance(self):
        self.panel.set_tool("circle")
        self._click(0.0, 0.0)
        self.panel.set_hover(3.0, 4.0)
        items = self.panel.preview_items()
        self.assertEqual(items[0]["kind"], "circle")
        self.assertAlmostEqual(items[0]["radius"], 5.0, delta=1e-9)

    def test_rectangle_preview_is_normalized(self):
        self.panel.set_tool("rectangle")
        self._click(20.0, 10.0)
        self.panel.set_hover(0.0, 0.0)
        item = self.panel.preview_items()[0]
        self.assertEqual(item["kind"], "rectangle")
        self.assertAlmostEqual(item["x0"], 0.0)
        self.assertAlmostEqual(item["x1"], 20.0)

    def test_preview_is_empty_without_pending_point(self):
        self.panel.set_tool("line")
        self.panel.set_hover(5.0, 5.0)
        self.assertEqual(self.panel.preview_items(), [])

    def test_preview_disappears_after_the_second_click(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(20.0, 0.0)
        self.panel.set_hover(30.0, 30.0)
        self.assertEqual(self.panel.preview_items(), [])

    def test_polyline_preview_from_last_point(self):
        self.panel.set_tool("polyline")
        self._click(0.0, 0.0)
        self._click(10.0, 0.0)
        self.panel.set_hover(10.0, 10.0)
        items = self.panel.preview_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(tuple(items[0]["p1"]), (10.0, 0.0))
        self.assertEqual(tuple(items[0]["p2"]), (10.0, 10.0))


class SeleccionYArrastreTest(_PanelTestCase):
    """S3 — seleccionar, arrastrar puntos y borrar entidades."""

    def test_drag_point_moves_the_line(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        self.panel.solve()
        entidad = self.panel.sketch.entities[0]
        self.panel.select_point(entidad.p2)
        self.assertEqual(self.panel.selected(), ("point", str(entidad.p2)))
        self.assertTrue(self.panel.move_point(entidad.p2, 30.0, 0.0))
        self.panel.end_drag()
        puntos = self.panel.display_points()
        x1, y1 = puntos[str(entidad.p1)]
        x2, y2 = puntos[str(entidad.p2)]
        self.assertAlmostEqual(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 30.0, delta=1e-6)

    def test_document_is_not_committed_until_end_drag(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        antes = dict(self.doc.features[self.sketch_feature.id].params or {})
        entidad = self.panel.sketch.entities[0]
        self.panel.move_point(entidad.p2, 30.0, 0.0)
        self.assertEqual(
            dict(self.doc.features[self.sketch_feature.id].params or {}), antes
        )
        self.panel.end_drag()
        self.assertNotEqual(
            dict(self.doc.features[self.sketch_feature.id].params or {}), antes
        )

    def test_select_entity_and_delete(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        self.panel.set_tool("line")
        self._click(40.0, 0.0)
        self._click(60.0, 0.0)
        self.assertEqual(len(self.panel.sketch.entities), 2)
        self.panel.select_entity(self.panel.sketch.entities[0].id)
        self.assertEqual(self.panel.selected()[0], "entity")
        self.panel.delete_selected()
        self.assertEqual(len(self.panel.sketch.entities), 1)
        self.assertEqual(len(self.panel.sketch.points), 2)

    def test_delete_point_removes_its_entities(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        entidad = self.panel.sketch.entities[0]
        self.panel.select_point(entidad.p1)
        self.panel.delete_selected()
        self.assertEqual(self.panel.sketch.entities, [])
        self.assertEqual(self.panel.sketch.points, [])

    def test_nearest_entity_finds_a_line(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        self.panel.set_tool("select")
        entidad = self.panel.sketch.entities[0]
        self.assertEqual(self.panel._nearest_entity(10.0, 0.1), str(entidad.id))
        self.assertIsNone(self.panel._nearest_entity(10.0, 50.0))

    def test_nearest_point_snaps_only_when_close(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        entidad = self.panel.sketch.entities[0]
        self.assertEqual(self.panel._nearest_point(0.1, 0.1), str(entidad.p1))
        self.assertIsNone(self.panel._nearest_point(10.0, 10.0))


class CotaAlVueloTest(_PanelTestCase):
    """S4 — `apply_last_dimension` fija la medida exacta y resuelve."""

    def test_line_dimension_sets_exact_length(self):
        self.panel.set_tool("line")
        self._click(0.0, 0.0)
        self._click(13.0, 0.0)  # a mano, a 13 mm
        cota = self.panel.apply_last_dimension(25.0)
        self.assertIsNotNone(cota)
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        entidad = self.panel.sketch.entities[0]
        puntos = self.panel.display_points()
        x1, y1 = puntos[str(entidad.p1)]
        x2, y2 = puntos[str(entidad.p2)]
        self.assertAlmostEqual(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 25.0, delta=1e-9)
        tipos = [c.get("type") for c in self.panel.sketch.constraints]
        self.assertIn("distance", tipos)

    def test_circle_dimension_sets_radius(self):
        self.panel.set_tool("circle")
        self._click(0.0, 0.0)
        self._click(7.0, 0.0)
        cota = self.panel.apply_last_dimension(12.0)
        self.assertIsNotNone(cota)
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        radios = self.panel.display_radii()
        circulo = self.panel.sketch.entities[0]
        self.assertAlmostEqual(float(radios[str(circulo.id)]), 12.0, delta=1e-9)

    def test_dimension_without_last_shape_returns_none(self):
        self.assertIsNone(self.panel.apply_last_dimension(10.0))


if __name__ == "__main__":
    unittest.main()
