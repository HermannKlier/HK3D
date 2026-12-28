# -*- coding: utf-8 -*-
"""Tests de S4 (panel de croquis) de `hk3d/ui/sketcher.py`.

Criterio S4: las acciones de UI (dibujar rectángulo, agregar restricciones de
coincidencia/horizontal/vertical/distancia) ejecutadas por los mismos slots Qt
que dispara el mouse (invocados en modo `offscreen`) producen un croquis con
`to_dict()` idéntico al del croquis equivalente de `examples/viga_parametrica.py`
(`beam_sketch`) y `dof == 0`; un croquis sobre-restringido muestra el estado de
conflicto y **no** modifica el documento.

Headless: el módulo fija `QT_QPA_PLATFORM=offscreen` **antes** de importar
PySide6, igual que `tests/test_ui_viewport.py`.

Depende de: hk3d/ui/sketcher.py, hk3d/sketch/{entities,solver,feature}.py,
hk3d/core/{model,errors}.py, examples/viga_parametrica.py y PySide6.
"""

import os
import sys
import unittest

# Headless antes de cualquier import de Qt (ver docstring del módulo).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples import viga_parametrica as viga  # noqa: E402
from hk3d.core.errors import Hk3dError  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.sketch.entities import Sketch  # noqa: E402
from hk3d.sketch.feature import sketch_profile  # noqa: E402
from hk3d.sketch.solver import CONSTRAINT_TYPES, RESIDUAL_TOL, SolveResult  # noqa: E402
from hk3d.ui.sketcher import TOOLS, SketchPanel  # noqa: E402

#: Lado del cuadrado de la viga (mm).
WIDTH = 25.4
HEIGHT = 25.4


def build_document():
    """Documento de la viga M1 con la feature `"sketch"` todavía vacía."""
    doc = Document(
        name="croquis viga",
        parameters={"L": 254.0, "B": float(WIDTH), "H": float(HEIGHT)},
    )
    feature = doc.add_feature(
        Feature(type="sketch", name="Croquis %gx%g" % (WIDTH, HEIGHT), params={})
    )
    return doc, feature


def reference_sketch_dict():
    """`Sketch.to_dict()` del croquis de referencia (`beam_sketch`, sin dimensiones)."""
    return Sketch.from_dict(viga.beam_sketch()).to_dict()


class SketchPanelBase(unittest.TestCase):
    """Base con QApplication cabeza de la suite (offscreen)."""

    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtWidgets

        for widget in QtWidgets.QApplication.topLevelWidgets():
            widget.close()

    def open_panel(self):
        """Panel nuevo sobre un documento con el croquis vacío, ya dentro del croquis."""
        doc, feature = build_document()
        panel = SketchPanel(doc)
        panel.enter_sketch(feature.id)
        return doc, feature, panel

    def run_viga_slots(self, panel):
        """Secuencia de slots de UI que arma el croquis de la viga (S4)."""
        lines = panel.draw_rectangle(0.0, 0.0, WIDTH, HEIGHT)
        self.assertEqual(lines, ["L1", "L2", "L3", "L4"])
        self.assertEqual(panel.add_coincident("p1", "p2"), "c1")
        self.assertEqual(panel.add_coincident("p3", "p4"), "c2")
        self.assertEqual(panel.add_coincident("p5", "p6"), "c3")
        self.assertEqual(panel.add_coincident("p7", "p0"), "c4")
        self.assertEqual(panel.add_horizontal("p0", "p1"), "c5")
        self.assertEqual(panel.add_horizontal("p4", "p5"), "c6")
        self.assertEqual(panel.add_vertical("p2", "p3"), "c7")
        self.assertEqual(panel.add_vertical("p6", "p7"), "c8")
        self.assertEqual(panel.add_distance("p0", "p1", "B"), "c9")
        self.assertEqual(panel.add_distance("p2", "p3", "H"), "c10")


class SketchPanelVigaTest(SketchPanelBase):
    """S4 — los slots de UI reproducen el croquis de la viga con dof 0."""

    def test_slots_produce_reference_to_dict_and_dof_zero(self):
        doc, feature, panel = self.open_panel()
        self.run_viga_slots(panel)
        result = panel.solve()

        self.assertIsInstance(result, SolveResult)
        self.assertTrue(result.converged)
        self.assertEqual(result.dof, 0)
        self.assertEqual(result.conflicts, [])
        self.assertLessEqual(result.residual_norm, RESIDUAL_TOL)

        # el croquis escrito en la feature es idéntico al de examples/viga_parametrica.py
        reference = viga.beam_sketch()
        self.assertEqual(feature.params, reference)
        self.assertEqual(
            Sketch.from_dict(feature.params).to_dict(), reference_sketch_dict()
        )

        # el panel muestra el resultado del solver
        self.assertTrue(panel.converged)
        self.assertFalse(panel.has_conflict)
        self.assertEqual(panel.dof, 0)
        self.assertEqual(panel.conflicts, [])
        self.assertLessEqual(panel.residual_norm, RESIDUAL_TOL)
        self.assertEqual(panel.solver_report()["dof"], 0)
        self.assertTrue(panel.solver_report()["converged"])
        self.assertIn("dof 0", panel.status_text())

        # la geometría resuelta es el cuadrado 25.4 x 25.4 en el origen
        profile = sketch_profile(doc, feature.id)
        self.assertEqual(len(profile), 4)
        xs = [point[0] for point in profile]
        ys = [point[1] for point in profile]
        self.assertAlmostEqual(min(xs), 0.0, delta=1e-6)
        self.assertAlmostEqual(max(xs), WIDTH, delta=1e-6)
        self.assertAlmostEqual(min(ys), 0.0, delta=1e-6)
        self.assertAlmostEqual(max(ys), HEIGHT, delta=1e-6)

    def test_solved_signal_reports_the_result(self):
        doc, feature, panel = self.open_panel()
        self.run_viga_slots(panel)
        seen = []
        panel.solved.connect(seen.append)
        result = panel.solve()
        self.assertEqual(seen, [result])


class SketchPanelConflictTest(SketchPanelBase):
    """S4 — croquis sobre-restringido: estado de conflicto y documento intacto."""

    def test_conflicting_distance_shows_conflict_and_leaves_document_unchanged(self):
        doc, feature, panel = self.open_panel()
        self.run_viga_slots(panel)
        self.assertTrue(panel.solve().converged)
        before = doc.to_dict()

        conflict_id = panel.add_distance("p0", "p1", 99.0)
        result = panel.solve()

        self.assertFalse(result.converged)
        self.assertIn(conflict_id, result.conflicts)
        self.assertTrue(panel.has_conflict)
        self.assertFalse(panel.converged)
        self.assertIn(conflict_id, panel.conflicts)
        self.assertIn("conflicto", panel.status_text())
        self.assertIn(conflict_id, panel.status_text())
        self.assertEqual(doc.to_dict(), before)

    def test_redundant_horizontal_on_a_vertical_edge_conflicts_without_writing(self):
        doc, feature, panel = self.open_panel()
        before = doc.to_dict()
        self.run_viga_slots(panel)
        conflict_id = panel.add_horizontal("p2", "p3")  # c11: p2-p3 ya es vertical
        result = panel.solve()

        self.assertFalse(result.converged)
        self.assertIn(conflict_id, result.conflicts)
        self.assertTrue(panel.has_conflict)
        self.assertIn(conflict_id, panel.status_text())
        # la feature del documento no cambió: nunca se escribió un croquis en conflicto
        self.assertEqual(feature.params, {})
        self.assertEqual(doc.to_dict(), before)


class SketchPanelMouseTest(SketchPanelBase):
    """S4 — el mouse dispara los mismos slots (clics sintéticos, offscreen)."""

    def _click_canvas(self, panel, world_x, world_y):
        from PySide6 import QtCore, QtGui

        px, py = panel.canvas.world_to_pixel(world_x, world_y)
        position = QtCore.QPointF(px, py)
        event = QtGui.QMouseEvent(
            QtCore.QEvent.MouseButtonPress,
            position,
            position,
            QtCore.Qt.LeftButton,
            QtCore.Qt.LeftButton,
            QtCore.Qt.NoModifier,
        )
        panel.canvas.mousePressEvent(event)

    def test_mouse_clicks_draw_the_rectangle_and_add_a_coincident(self):
        doc, feature, panel = self.open_panel()
        panel.canvas.resize(240, 240)
        self.assertIn("rectangle", TOOLS)
        panel.set_tool("rectangle")
        self._click_canvas(panel, 0.0, 0.0)
        self._click_canvas(panel, WIDTH, HEIGHT)

        sketch = panel.sketch
        self.assertEqual([point.id for point in sketch.points],
                         ["p0", "p1", "p2", "p3", "p4", "p5", "p6", "p7"])
        self.assertEqual([line.id for line in sketch.entities], ["L1", "L2", "L3", "L4"])
        self.assertTrue(sketch.points[0].fixed)
        self.assertEqual((sketch.entities[0].p1, sketch.entities[0].p2), ("p0", "p1"))
        self.assertEqual((sketch.entities[3].p1, sketch.entities[3].p2), ("p6", "p7"))
        # mismos puntos que el rectángulo dibujado con el slot directo (tolerancia de px)
        reference = Sketch.from_dict(reference_sketch_dict())
        for index, point in enumerate(sketch.points):
            expected = reference.points[index]
            self.assertAlmostEqual(point.x, expected.x, delta=1e-6)
            self.assertAlmostEqual(point.y, expected.y, delta=1e-6)

        # segunda herramienta por el mouse: coincidencia entre p1 y p2
        panel.set_tool("coincident")
        self._click_canvas(panel, sketch.points[1].x, sketch.points[1].y)
        self._click_canvas(panel, sketch.points[2].x, sketch.points[2].y)
        self.assertEqual(len(sketch.constraints), 1)
        constraint = sketch.constraints[0]
        self.assertEqual(constraint["type"], "coincident")
        self.assertEqual(constraint["points"], ["p1", "p2"])

    def test_unknown_tool_is_rejected(self):
        doc, feature, panel = self.open_panel()
        with self.assertRaises(ValueError):
            panel.set_tool("cortar")

    def test_panel_paints_offscreen_and_shows_the_solver_report(self):
        doc, feature, panel = self.open_panel()
        self.run_viga_slots(panel)
        panel.solve()
        panel.resize(400, 300)
        pixmap = panel.grab()
        self.assertFalse(pixmap.isNull())
        self.assertTrue(panel.status_label.text())
        self.assertIn("dof", panel.report_label.text())
        self.assertIn("converged", panel.report_label.text())


class SketchPanelConstraintsTest(SketchPanelBase):
    """S4 — las 11 restricciones de M3 se aplican desde el panel."""

    def test_all_eleven_constraint_types_are_applicable(self):
        doc, feature, panel = self.open_panel()
        for ctype in CONSTRAINT_TYPES:
            self.assertTrue(hasattr(panel, "add_" + ctype), ctype)

        coords = ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (20.0, 5.0))
        point_ids = [panel.add_point(x, y) for x, y in coords]
        self.assertEqual(point_ids, ["p0", "p1", "p2", "p3", "p4"])
        self.assertEqual(panel.add_line("p0", "p1"), "L1")
        self.assertEqual(panel.add_line("p2", "p3"), "L2")
        self.assertEqual(panel.add_circle("p4", 5.0), "K1")
        self.assertEqual(panel.add_arc("p4", "p0", "p1"), "A1")
        self.assertEqual(panel.add_spline(["p0", "p2", "p3"]), "S1")

        constraint_ids = [
            panel.add_coincident("p0", "p1"),
            panel.add_horizontal("p0", "p1"),
            panel.add_vertical("p2", "p3"),
            panel.add_parallel("L1", "L2"),
            panel.add_perpendicular("L1", "L2"),
            panel.add_tangent("L1", "K1"),
            panel.add_distance("p0", "p1", 10.0),
            panel.add_angle("L1", "L2", 90.0),
            panel.add_radius("K1", 5.0),
            panel.add_equal("L1", "L2"),
            panel.add_symmetric("p2", "p3", "L1"),
        ]
        self.assertEqual(
            constraint_ids, ["c%d" % (index + 1) for index in range(len(CONSTRAINT_TYPES))]
        )
        self.assertTrue(panel.sketch.validate())
        types = [spec["type"] for spec in panel.sketch.constraints]
        self.assertEqual(sorted(types), sorted(CONSTRAINT_TYPES))
        # el solver acepta el conjunto completo (aunque no converja)
        result = panel.solve()
        self.assertIsInstance(result, SolveResult)

    def test_generic_add_constraint_and_unknown_type_are_validated(self):
        doc, feature, panel = self.open_panel()
        panel.add_point(0.0, 0.0)
        panel.add_point(10.0, 0.0)
        cid = panel.add_constraint(
            {"type": "distance", "points": ["p0", "p1"], "value": 10.0}
        )
        self.assertEqual(cid, "c1")
        self.assertEqual(panel.sketch.constraints[0]["value"], 10.0)
        with self.assertRaises(Hk3dError):
            panel.add_constraint({"type": "inventada", "points": ["p0", "p1"]})
        with self.assertRaises(Hk3dError):
            panel.add_coincident("p0", "no-existe")


class SketchPanelPreserveTest(SketchPanelBase):
    """El panel entra a un croquis existente sin tocar el resto del documento."""

    def test_enter_sketch_loads_existing_sketch_and_keeps_other_features(self):
        doc = Document(
            name="con croquis",
            parameters={"L": 254.0, "B": float(WIDTH), "H": float(HEIGHT)},
        )
        sketch_feature = doc.add_feature(
            Feature(type="sketch", name="Croquis", params=viga.beam_sketch())
        )
        extrude = doc.add_feature(
            Feature(type="extrude", name="Viga", params={"depth": "L"})
        )
        before_extrude = dict(extrude.params)

        panel = SketchPanel(doc, sketch_feature.id)
        self.assertEqual(panel.sketch.to_dict(), reference_sketch_dict())
        result = panel.solve()
        self.assertTrue(result.converged)
        self.assertEqual(result.dof, 0)
        self.assertEqual(sketch_feature.params, viga.beam_sketch())
        self.assertEqual(extrude.params, before_extrude)

    def test_non_sketch_feature_is_rejected(self):
        doc = Document(name="otra cosa")
        extrude = doc.add_feature(
            Feature(type="extrude", name="Extrusión", params={"depth": 10.0})
        )
        panel = SketchPanel(doc)
        with self.assertRaises(Hk3dError):
            panel.enter_sketch(extrude.id)
        with self.assertRaises(Hk3dError):
            panel.enter_sketch("no-existe")
        # sin croquis abierto, los slots de edición fallan con mensaje claro
        with self.assertRaises(Hk3dError):
            panel.add_point(1.0, 2.0)


if __name__ == "__main__":
    unittest.main()
