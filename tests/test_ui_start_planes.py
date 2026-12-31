# -*- coding: utf-8 -*-
"""Tests: pantalla de inicio (estilo Fusion), croquis grande, planos y cota por mouse."""

import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.ui.app import MainWindow  # noqa: E402
from hk3d.ui.sketcher import SketchPanel  # noqa: E402
from hk3d.ui.start import StartDialog  # noqa: E402


class _QtTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtWidgets

        for widget in QtWidgets.QApplication.topLevelWidgets():
            widget.close()


class StartDialogTest(_QtTestCase):
    """Pantalla de inicio tipo Fusion."""

    def test_has_the_cards(self):
        dialogo = StartDialog()
        self.assertIn("part", dialogo.botones)
        self.assertIn("example", dialogo.botones)
        self.assertIn("assembly", dialogo.botones)
        self.assertIn("drawing", dialogo.botones)
        self.assertTrue(dialogo.botones["part"].isEnabled())
        self.assertFalse(dialogo.botones["assembly"].isEnabled())
        self.assertFalse(dialogo.botones["drawing"].isEnabled())

    def test_choosing_part_accepts_with_kind(self):
        from PySide6 import QtWidgets

        dialogo = StartDialog()
        self.assertEqual(dialogo.choose("part"), "part")
        self.assertEqual(dialogo.result(), QtWidgets.QDialog.Accepted)
        self.assertEqual(dialogo.kind, "part")

    def test_disabled_card_does_nothing(self):
        dialogo = StartDialog()
        self.assertIsNone(dialogo.choose("assembly"))
        self.assertIsNone(dialogo.kind)

    def test_units_text_says_millimeters(self):
        from hk3d.ui import start

        self.assertIn("mm", start.UNIDADES_TEXTO)


class CroquisGrandeTest(_QtTestCase):
    """Croquis grande: se ocultan los paneles y el lienzo Crece."""

    def _window(self):
        window = MainWindow(Document(name="grande"), OccBackend())
        self.addCleanup(window.close)
        return window

    def test_focus_hides_other_panels_and_toggle_restores(self):
        window = self._window()
        self.assertTrue(window.set_sketch_focus(True))
        for widget in (window.tree, window.timeline, window.viewport_widget, window.inspector):
            self.assertTrue(widget.isHidden())
        self.assertGreaterEqual(window.sketch_panel.minimumHeight(), 500)
        self.assertFalse(window.toggle_sketch_focus())
        self.assertFalse(window.viewport_widget.isHidden())

    def test_new_sketch_keeps_the_3d_view_visible(self):
        # M13c: crear un croquis ya no oculta la vista 3D (el croquis grande es
        # un modo explícito).
        window = self._window()
        window.new_sketch()
        self.assertFalse(getattr(window, "_sketch_focus", False))
        self.assertFalse(window.viewport_widget.isHidden())


class PlanosDeCroquisTest(_QtTestCase):
    """M11: croquis en plano XZ/YZ → extrusión por la normal del plano."""

    def _window(self):
        window = MainWindow(Document(name="planos"), OccBackend())
        self.addCleanup(window.close)
        return window

    def _cuadrado(self, panel):
        panel.set_tool("polyline")
        for punto in ((0.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 10.0)):
            panel.canvas.pointClicked.emit(*punto)
        panel.close_polyline()
        return panel

    def test_xz_sketch_extrudes_along_y(self):
        window = self._window()
        window.new_sketch("XZ")
        self._cuadrado(window.sketch_panel)
        window.sketch_panel.solve()
        self.assertTrue(window.sketch_panel.converged)
        window.add_extrude(5.0)
        report = recompute(window.document, window.kernel)
        forma = [r.shape for r in report.values() if r.shape is not None
                 and not isinstance(r.shape, (list, tuple))]
        self.assertTrue(forma)
        self.assertAlmostEqual(window.kernel.volume(forma[-1]), 1000.0, delta=0.01)

    def test_plane_is_recorded_in_the_sketch_feature(self):
        window = self._window()
        fid = window.new_sketch("YZ")
        plano = window.document.features[fid].params.get("plane") or {}
        self.assertEqual(plano.get("name"), "YZ")
        self.assertAlmostEqual(plano["normal"][0], 1.0)


class CroquisEnCaraTest(_QtTestCase):
    """M11: croquis sobre la cara elegida en el viewport (estilo Fusion)."""

    def test_sketch_on_picked_face_uses_its_plane(self):
        from examples.viga_parametrica import build_viga_document
        from hk3d.core.topo_id import Ref
        from hk3d.features.base import document_topo
        from hk3d.kernel import shapes as _shapes

        doc = build_viga_document()[0]
        kernel = OccBackend()
        window = MainWindow(doc, kernel)
        self.addCleanup(window.close)
        report = recompute(doc, kernel)
        fid, shape = [
            (f, r.shape) for f, r in report.items()
            if r.shape is not None and not isinstance(r.shape, (list, tuple))
        ][0]
        topo = document_topo(doc)
        tid = [
            i for i in topo.ids_of(shape, "face")
            if abs(_shapes.face_centroid(topo.resolve(fid, i))[2]) < 1e-6
        ][0]
        nuevo = window.new_sketch_on_face(Ref(fid, tid, "face"))
        self.assertIsNotNone(nuevo)
        plano = doc.features[nuevo].params.get("plane") or {}
        self.assertEqual(plano.get("name"), "Cara")
        self.assertAlmostEqual(plano["origin"][2], 0.0, delta=1e-6)
        self.assertAlmostEqual(abs(plano["normal"][2]), 1.0, delta=1e-6)

    def test_without_picked_face_returns_none(self):
        window = MainWindow(Document(name="sin cara"), OccBackend())
        self.addCleanup(window.close)
        self.assertIsNone(window.new_sketch_on_face())


class CotaConElMouseTest(_QtTestCase):
    """Cota con el mouse: clic en la línea/círculo → restricción y solve."""

    def setUp(self):
        self.doc = Document(name="cota mouse")
        from hk3d.core.model import Feature

        self.sketch_feature = Feature(type="sketch", name="croquis", params={})
        self.doc.add_feature(self.sketch_feature)
        self.panel = SketchPanel(self.doc, self.sketch_feature.id)

    def _click(self, x, y):
        self.panel.canvas.pointClicked.emit(float(x), float(y))

    def _linea(self, x0, y0, x1, y1):
        self.panel.set_tool("line")
        self._click(x0, y0)
        self._click(x1, y1)

    def _largo(self):
        entidad = self.panel.sketch.entities[0]
        puntos = self.panel.display_points()
        a = puntos[str(entidad.p1)]
        b = puntos[str(entidad.p2)]
        return ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5

    def test_click_on_line_with_dimension_value_moves_geometry(self):
        self._linea(0.0, 0.0, 13.0, 0.0)
        self.panel.set_tool("dimension")
        self.panel.dimension_field.setText("30")
        self.panel.dimension_click(6.0, 0.0)  # punto medio de la línea
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        self.assertAlmostEqual(self._largo(), 30.0, delta=1e-9)
        self.assertIn("distance", [c.get("type") for c in self.panel.sketch.constraints])

    def test_click_with_empty_field_uses_current_measure(self):
        self._linea(0.0, 0.0, 13.0, 0.0)
        self.panel.set_tool("dimension")
        self.panel.dimension_field.setText("")
        self.panel.dimension_click(6.0, 0.0)
        tipos = [c.get("type") for c in self.panel.sketch.constraints]
        self.assertIn("distance", tipos)
        self.assertAlmostEqual(self._largo(), 13.0, delta=1e-6)

    def test_circle_dimension_sets_radius(self):
        self.panel.set_tool("circle")
        self._click(0.0, 0.0)
        self._click(7.0, 0.0)
        self.panel.set_tool("dimension")
        self.panel.dimension_field.setText("12")
        self.panel.dimension_click(7.0, 0.0)  # sobre la circunferencia
        self.assertTrue(self.panel.converged, self.panel.solver_report())
        self.assertAlmostEqual(
            float(self.panel.display_radii()[self.panel.sketch.entities[0].id]),
            12.0, delta=1e-9)

    def test_two_point_clicks_make_a_dimension(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        self.panel.set_tool("dimension")
        self.panel.dimension_field.setText("25")
        self.panel.dimension_click(0.0, 0.0)   # punto 1
        self.panel.dimension_click(20.0, 0.0)  # punto 2
        self.assertAlmostEqual(self._largo(), 25.0, delta=1e-9)

    def test_measure_reports_length(self):
        self._linea(0.0, 0.0, 20.0, 0.0)
        medidas = self.panel.measure(self.panel.sketch.entities[0].id)
        self.assertIsNotNone(medidas)
        self.assertAlmostEqual(medidas["length"], 20.0, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
