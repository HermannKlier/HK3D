# -*- coding: utf-8 -*-
"""Tests de S5 (inspector de propiedades) de `hk3d/ui/inspector.py`.

Criterios observables (odd/tasks/hk3d-m4-ui.md, S5):
- escribir `"L/2"` en el parámetro `H` con `L = 254.0` deja `H = 127.0` en el
  documento (`Document.parameters`) y dispara `recompute`;
- escribir una expresión inválida (`"L/"`, `"__import__('os')"`) devuelve el
  mensaje de `ExpressionError` en el inspector y deja `doc.to_dict()` sin
  cambios (sin estado parcial);
- un cambio de parámetro que rompe una `Ref` muestra `BrokenReference` con el
  `topo_id` afectado.

Headless: el módulo fija `QT_QPA_PLATFORM=offscreen` **antes** de importar
PySide6 (igual que `tests/test_ui_viewport.py`), y los slots del panel se
invocan directamente, sin ventana ni mouse real.

Depende de: hk3d/ui/inspector.py, hk3d/features/*, hk3d/sketch/entities.py,
hk3d/core/{errors,graph,model,parameters,topo_id}.py, hk3d/kernel/occ.py y
PySide6.
"""

import copy
import os
import sys
import unittest

# Headless antes de cualquier import de Qt (ver docstring del módulo).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6 import QtWidgets  # noqa: E402

import hk3d.features  # noqa: E402,F401  (registra croquis y las 9 features)
from hk3d.core.errors import ExpressionError  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.parameters import evaluate  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.features.base import document_topo  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.sketch.entities import Line, Point, Sketch  # noqa: E402
from hk3d.ui.inspector import Inspector  # noqa: E402

#: Largo, base y altura de la viga M1 (mm).
LENGTH = 254.0
WIDTH = 25.4
HEIGHT = 25.4
#: Perfil cuadrado 20 x 20 del cubo usado en el caso de referencia rota (mm).
BOX_PROFILE = [[0.0, 0.0], [20.0, 0.0], [20.0, 20.0], [0.0, 20.0]]
#: Ángulo del patrón circular que deja las copias giradas (normales distintas).
PATTERN_ANGLE = 30.0


class _RecordingKernel(object):
    """Proxy del kernel OCCT que anota las operaciones invocadas."""

    def __init__(self):
        self._real = OccBackend()
        self.calls = []

    def __getattr__(self, name):
        attr = getattr(self._real, name)
        if not callable(attr):
            return attr

        def wrapper(*args, **kwargs):
            self.calls.append(name)
            return attr(*args, **kwargs)

        return wrapper


def beam_sketch_params(width, height):
    """Croquis del cuadrado `width` x `height` con dimensiones `B` y `H` (viga M1)."""
    points = [
        Point(id="p0", x=0.0, y=0.0, fixed=True),
        Point(id="p1", x=width + 0.4, y=0.5),
        Point(id="p2", x=width + 0.6, y=-0.4),
        Point(id="p3", x=width + 0.3, y=height + 0.4),
        Point(id="p4", x=width - 0.4, y=height + 0.5),
        Point(id="p5", x=-0.3, y=height + 0.6),
        Point(id="p6", x=0.4, y=height - 0.5),
        Point(id="p7", x=-0.5, y=0.3),
    ]
    entities = [
        Line(id="L1", p1="p0", p2="p1"),
        Line(id="L2", p1="p2", p2="p3"),
        Line(id="L3", p1="p4", p2="p5"),
        Line(id="L4", p1="p6", p2="p7"),
    ]
    constraints = [
        {"id": "c1", "type": "coincident", "points": ["p1", "p2"]},
        {"id": "c2", "type": "coincident", "points": ["p3", "p4"]},
        {"id": "c3", "type": "coincident", "points": ["p5", "p6"]},
        {"id": "c4", "type": "coincident", "points": ["p7", "p0"]},
        {"id": "c5", "type": "horizontal", "points": ["p0", "p1"]},
        {"id": "c6", "type": "horizontal", "points": ["p4", "p5"]},
        {"id": "c7", "type": "vertical", "points": ["p2", "p3"]},
        {"id": "c8", "type": "vertical", "points": ["p6", "p7"]},
        {"id": "c9", "type": "distance", "points": ["p0", "p1"], "value": "B"},
        {"id": "c10", "type": "distance", "points": ["p2", "p3"], "value": "H"},
    ]
    sketch = Sketch(points=points, entities=entities, constraints=constraints)
    return dict(sketch.to_dict(), B="B", H="H")


def build_beam_doc(length=LENGTH, width=WIDTH, height=HEIGHT):
    """Viga M1: croquis restringido (`B`, `H`) + `extrude` de largo `L`."""
    doc = Document(
        name="viga M1",
        parameters={"L": float(length), "B": float(width), "H": float(height)},
    )
    sketch = doc.add_feature(
        Feature(type="sketch", name="Croquis %gx%g" % (width, height),
                params=beam_sketch_params(width, height))
    )
    extrude = doc.add_feature(
        Feature(
            type="extrude",
            name="Viga %g mm" % length,
            params={"depth": "L"},
            inputs=[Ref(sketch.id, "profile", "face")],
        )
    )
    return doc, sketch, extrude


def build_pattern_ref_document(count=2.0, angle=PATTERN_ANGLE):
    """Documento con un patrón circular y una `Ref` a una cara de la copia girada.

    La `Ref` pertenece a la feature `pattern` (cara creada por ella) y la usa un
    `hole` aguas abajo; con `N = 2` resuelve, y al bajar `N` a `1` la copia
    girada desaparece y la referencia se rompe.
    """
    kernel = OccBackend()
    doc = Document(
        name="patrón circular",
        parameters={"N": float(count), "A": float(angle)},
    )
    box = doc.add_feature(
        Feature(type="extrude", name="Caja 20", params={"profile": BOX_PROFILE, "depth": 20.0})
    )
    pattern = doc.add_feature(
        Feature(
            type="pattern",
            name="Patrón circular",
            params={
                "pattern": {"kind": "circular"},
                "count": "N",
                "step_angle_deg": "A",
                "axis_origin": [0.0, 0.0, 0.0],
                "axis_direction": [0.0, 0.0, 1.0],
            },
            inputs=[Ref(box.id, "body", "face")],
        )
    )
    report = recompute(doc, kernel)
    topo = document_topo(doc)
    shape = report[pattern.id].shape
    topo_id = None
    for candidate in topo.ids_of(shape, "face"):
        if not candidate.startswith(pattern.id + ":"):
            continue
        # La cara girada de la copia: normal no alineada con los ejes.
        resolved = topo.resolve(pattern.id, candidate)
        from hk3d.kernel.shapes import face_normal

        normal = face_normal(resolved)
        if normal is not None and abs(abs(normal[0]) - 1.0) > 1e-6:
            topo_id = candidate
            break
    if topo_id is None:
        raise AssertionError("no se encontró la cara girada de la copia del patrón")
    hole = doc.add_feature(
        Feature(
            type="hole",
            name="Agujero",
            params={"diameter": 2.0, "depth": 2.0},
            inputs=[Ref(pattern.id, "body", "face"), Ref(pattern.id, topo_id, "face")],
        )
    )
    recompute(doc, kernel)
    return doc, pattern, hole, topo_id


class _InspectorTestCase(unittest.TestCase):
    """Base con la `QApplication` offscreen creada una vez (el panel es un QWidget)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class InspectorDocumentParameterTest(_InspectorTestCase):
    """S5 — parámetros del documento: expresión válida, inválida y ref rota."""

    def setUp(self):
        self.kernel = _RecordingKernel()
        self.doc, self.sketch, self.extrude = build_beam_doc()
        self.inspector = Inspector(self.doc, self.kernel)

    def tearDown(self):
        self.inspector.close()

    def test_expression_L_over_2_in_H_sets_127_and_triggers_recompute(self):
        reports = []
        self.inspector.documentRecomputed.connect(reports.append)
        calls_before = len(self.kernel.calls)

        result = self.inspector.apply_document_parameter("H", "L/2")

        self.assertTrue(result["ok"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["error_type"], None)
        self.assertEqual(result["expression"], "L/2")
        self.assertEqual(result["scope"], "document")
        self.assertAlmostEqual(result["value"], 127.0, delta=1e-9)
        self.assertEqual(self.doc.parameters["H"], 127.0)
        # dispara recompute: la viga se vuelve a teselar con H = 127 mm
        self.assertEqual(len(reports), 1)
        self.assertIs(result["report"], reports[0])
        shape = reports[0][self.extrude.id].shape
        self.assertAlmostEqual(
            self.kernel.volume(shape), LENGTH * WIDTH * 127.0, delta=0.1
        )
        self.assertGreater(len(self.kernel.calls), calls_before)
        self.assertEqual(self.inspector.error_text(), "")

    def test_invalid_expression_reports_ExpressionError_and_leaves_document_unchanged(self):
        before = copy.deepcopy(self.doc.to_dict())
        errors = []
        self.inspector.errorReported.connect(errors.append)
        recomputed = []
        self.inspector.documentRecomputed.connect(recomputed.append)
        changed = []
        self.inspector.documentChanged.connect(changed.append)

        for expression in ("L/", "__import__('os')"):
            with self.subTest(expression=expression):
                with self.assertRaises(ExpressionError) as cm:
                    evaluate(expression, self.doc.parameters)
                message = str(cm.exception)

                result = self.inspector.apply_document_parameter("H", expression)

                self.assertFalse(result["ok"])
                self.assertEqual(result["error_type"], "ExpressionError")
                self.assertEqual(result["error"], message)
                self.assertIsNone(result["value"])
                self.assertIsNone(result["report"])
                self.assertIsNone(result["topo_id"])
                self.assertIn(message, self.inspector.error_text())
                self.assertIn(message, errors)
                # nada de estado parcial en el documento ni en los parámetros
                self.assertEqual(self.doc.to_dict(), before)
                self.assertEqual(self.doc.parameters["H"], HEIGHT)
                self.assertEqual(recomputed, [])
                self.assertEqual(changed, [])

    def test_broken_reference_reports_the_affected_topo_id(self):
        doc, pattern, hole, topo_id = build_pattern_ref_document()
        kernel = OccBackend()
        inspector = Inspector(doc, kernel)
        try:
            before = copy.deepcopy(doc.to_dict())
            errors = []
            inspector.errorReported.connect(errors.append)

            result = inspector.apply_document_parameter("N", "1")

            self.assertFalse(result["ok"])
            self.assertEqual(result["error_type"], "BrokenReference")
            self.assertEqual(result["topo_id"], topo_id)
            self.assertIn("topo_id=%s" % topo_id, result["error"])
            self.assertIn("referencia rota", result["error"])
            self.assertIn(topo_id, inspector.error_text())
            self.assertIn(result["error"], errors)
            self.assertIsNone(result["report"])
            # el documento vuelve al estado previo: no queda la ref rota
            self.assertEqual(doc.to_dict(), before)
            self.assertEqual(doc.parameters["N"], 2.0)
        finally:
            inspector.close()


class InspectorFeatureParameterTest(_InspectorTestCase):
    """S5 — parámetros de la feature seleccionada y conservación del alta simple."""

    def setUp(self):
        self.kernel = _RecordingKernel()
        self.doc, self.sketch, self.extrude = build_beam_doc()
        self.inspector = Inspector(self.doc, self.kernel)

    def tearDown(self):
        self.inspector.close()

    def test_plain_number_in_a_document_parameter_still_applies(self):
        reports = []
        self.inspector.documentRecomputed.connect(reports.append)

        result = self.inspector.apply_document_parameter("L", "508")

        self.assertTrue(result["ok"])
        self.assertEqual(self.doc.parameters["L"], 508.0)
        self.assertEqual(len(reports), 1)
        shape = reports[0][self.extrude.id].shape
        self.assertAlmostEqual(
            self.kernel.volume(shape), 508.0 * WIDTH * HEIGHT, delta=0.1
        )

    def test_feature_parameter_expression_applies_and_recomputes(self):
        reports = []
        self.inspector.documentRecomputed.connect(reports.append)

        result = self.inspector.apply_feature_parameter(
            self.extrude.id, "depth", "L/2"
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["scope"], "feature")
        self.assertEqual(result["feature_id"], self.extrude.id)
        self.assertEqual(self.extrude.params["depth"], "L/2")
        self.assertAlmostEqual(result["value"], 127.0, delta=1e-9)
        self.assertEqual(len(reports), 1)
        shape = reports[0][self.extrude.id].shape
        self.assertAlmostEqual(
            self.kernel.volume(shape), LENGTH * WIDTH * HEIGHT / 2.0, delta=0.1
        )

    def test_feature_parameter_invalid_expression_leaves_feature_unchanged(self):
        before = copy.deepcopy(self.doc.to_dict())

        result = self.inspector.apply_feature_parameter(
            self.extrude.id, "depth", "L/"
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_type"], "ExpressionError")
        self.assertIn("expresión no expresable", result["error"])
        self.assertEqual(self.extrude.params["depth"], "L")
        self.assertEqual(self.doc.to_dict(), before)


class InspectorWidgetTest(_InspectorTestCase):
    """S5 — el panel Qt (offscreen) aplica por los mismos slots que el mouse."""

    def setUp(self):
        self.kernel = _RecordingKernel()
        self.doc, self.sketch, self.extrude = build_beam_doc()
        self.inspector = Inspector(self.doc, self.kernel)

    def tearDown(self):
        self.inspector.close()

    def test_fields_and_apply_button_use_the_document_slot(self):
        reports = []
        self.inspector.documentRecomputed.connect(reports.append)

        self.inspector.name_field.setText("H")
        self.inspector.expression_field.setText("L/2")
        self.inspector.apply_document_button.click()

        self.assertEqual(self.doc.parameters["H"], 127.0)
        self.assertEqual(len(reports), 1)
        self.assertEqual(self.inspector.error_text(), "")
        self.assertEqual(self.inspector.document_parameters()["H"], 127.0)

    def test_invalid_expression_shows_the_message_in_the_panel(self):
        before = copy.deepcopy(self.doc.to_dict())

        self.inspector.name_field.setText("H")
        self.inspector.expression_field.setText("__import__('os')")
        self.inspector.apply_document_button.click()

        self.assertIn("función no permitida", self.inspector.error_text())
        self.assertEqual(self.doc.to_dict(), before)

    def test_selecting_a_feature_routes_apply_to_the_feature(self):
        self.inspector.select_feature(self.extrude.id)
        self.assertEqual(self.inspector.selected_feature(), self.extrude.id)
        self.assertIn("depth", self.inspector.feature_parameters())

        self.inspector.name_field.setText("depth")
        self.inspector.expression_field.setText("L/2")
        self.inspector.apply_feature_button.click()

        self.assertEqual(self.extrude.params["depth"], "L/2")
        self.assertEqual(self.doc.parameters, {"L": LENGTH, "B": WIDTH, "H": HEIGHT})

    def test_new_document_parameters_can_be_defined_from_the_panel(self):
        empty = Document(name="vacío")
        inspector = Inspector(empty, self.kernel)
        try:
            for name, expression in (("L", "254.0"), ("B", "25.4"), ("H", "25.4")):
                inspector.name_field.setText(name)
                inspector.expression_field.setText(expression)
                inspector.apply_document_button.click()
            self.assertEqual(empty.parameters, {"L": 254.0, "B": 25.4, "H": 25.4})
            self.assertEqual(inspector.document_parameters(), empty.parameters)
            self.assertEqual(inspector.error_text(), "")
        finally:
            inspector.close()


if __name__ == "__main__":
    unittest.main()
