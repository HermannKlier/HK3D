# -*- coding: utf-8 -*-
"""Tests de S1 (la app desktop arranca sobre un documento) de `hk3d/ui/app.py`.

Criterios observables (odd/tasks/hk3d-m4-ui.md, S1):
- `hk3d/ui/app.py` expone `MainWindow` (Qt) con viewport, timeline, inspector,
  panel de croquis y árbol de documento cargados desde el `Document` de
  `hk3d/core/serialize.py`;
- con `QT_QPA_PLATFORM=offscreen`, `.venv/bin/python -m hk3d.ui.app <doc con 2
  features>` arranca, construye `MainWindow`, carga el documento y termina con
  código 0 (smoke test con cierre programático a los ~200 ms).

Además verifica las `QAction` públicas del flujo de armado (base de S8):
- existen como `QAction` disparables en offscreen con `.trigger()`;
- la secuencia de acciones arma la viga M3 (rectángulo + restricciones +
  extrude) con el `geometry_hash` dorado y volumen 163870.6 mm³ (±0.1).

Headless: el módulo fija `QT_QPA_PLATFORM=offscreen` **antes** de importar
PySide6, igual que `tests/test_ui_viewport.py`.

Depende de: hk3d/ui/app.py, examples/viga_parametrica.py,
hk3d/core/{serialize,model}.py, hk3d/kernel/occ.py y PySide6.
"""

import os
import subprocess
import sys
import tempfile
import unittest

# Headless antes de cualquier import de Qt (ver docstring del módulo).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples import viga_parametrica as viga  # noqa: E402
from hk3d.core.model import Document, geometry_hash  # noqa: E402
from hk3d.core.serialize import load, save  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.ui.app import MainWindow  # noqa: E402

#: Volumen esperado de la viga 254 × 25.4 × 25.4 mm (mm³).
VIGA_VOLUME = 254.0 * 25.4 * 25.4
#: Largo, base y altura de la viga M1 (mm).
LENGTH = 254.0
WIDTH = 25.4
HEIGHT = 25.4


class _AppTestCase(unittest.TestCase):
    """Base con QApplication offscreen creada una vez por la suite."""

    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtWidgets

        for widget in QtWidgets.QApplication.topLevelWidgets():
            widget.close()


class AppEntrypointSmokeTest(unittest.TestCase):
    """S1 — `python -m hk3d.ui.app <doc.hk3d>` arranca y termina con código 0."""

    def test_module_entrypoint_opens_two_feature_document_and_exits_zero(self):
        kernel = OccBackend()
        doc, sketch, extrude = viga.build_viga_document()
        with tempfile.TemporaryDirectory(prefix="hk3d-ui-app-") as tmp:
            path = os.path.join(tmp, "viga.hk3d")
            save(doc, path)
            self.assertEqual(len(load(path).features), 2)
            env = dict(os.environ)
            env["QT_QPA_PLATFORM"] = "offscreen"
            result = subprocess.run(
                [sys.executable, "-m", "hk3d.ui.app", path],
                cwd=PROJECT_ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=180,
            )
        self.assertEqual(
            result.returncode,
            0,
            "stderr:\n%s\nstdout:\n%s"
            % (result.stderr.decode("utf-8", "replace"), result.stdout.decode("utf-8", "replace")),
        )


class MainWindowTest(_AppTestCase):
    """S1 — `MainWindow` construye los paneles sobre el documento cargado."""

    def test_main_window_builds_all_panels_and_loads_document(self):
        kernel = OccBackend()
        doc, sketch, extrude = viga.build_viga_document()
        window = MainWindow(doc, kernel)
        self.addCleanup(window.close)

        self.assertIs(window.document, doc)
        self.assertIs(window.viewport_widget.viewport, window.viewport)
        self.assertEqual(window.timeline.features(), [sketch.id, extrude.id])
        self.assertEqual(window.tree.items(), [sketch.id, extrude.id])
        self.assertEqual(window.inspector.document_parameters()["L"], LENGTH)
        self.assertIsNotNone(window.sketch_panel)
        # el viewport tiene la geometría recomputada del documento
        self.assertIn(extrude.id, window.viewport.bodies)

    def test_set_document_relinks_every_panel(self):
        kernel = OccBackend()
        first, _sketch, _extrude = viga.build_viga_document()
        second = Document(name="otro")
        window = MainWindow(first, kernel)
        self.addCleanup(window.close)
        window.set_document(second)
        self.assertIs(window.document, second)
        self.assertEqual(window.timeline.features(), [])
        self.assertEqual(window.tree.items(), [])
        self.assertEqual(window.inspector.document_parameters(), {})

    def test_public_actions_exist_and_are_qt_actions(self):
        from PySide6 import QtGui

        kernel = OccBackend()
        window = MainWindow(Document(name="vacío"), kernel)
        self.addCleanup(window.close)
        names = (
            "action_new_document",
            "action_new_sketch",
            "action_draw_rectangle",
            "action_add_coincident",
            "action_add_horizontal",
            "action_add_vertical",
            "action_add_distance",
            "action_add_extrude",
            "action_export_step",
        )
        for name in names:
            action = getattr(window, name)
            self.assertIsInstance(action, QtGui.QAction, name)
            self.assertTrue(action.isEnabled(), name)


class MainWindowVigaActionsTest(_AppTestCase):
    """Base de S8 — la secuencia de `QAction` arma la viga M3 con el hash dorado."""

    def test_action_sequence_builds_viga_with_golden_geometry_hash(self):
        kernel = OccBackend()
        window = MainWindow(Document(name="documento vacío"), kernel)
        self.addCleanup(window.close)

        window.action_new_sketch.trigger()
        window.action_draw_rectangle.trigger()
        for _ in range(4):
            window.action_add_coincident.trigger()
        for _ in range(2):
            window.action_add_horizontal.trigger()
        for _ in range(2):
            window.action_add_vertical.trigger()
        for _ in range(2):
            window.action_add_distance.trigger()
        window.action_solve_sketch.trigger()
        window.action_add_extrude.trigger()

        # define L, B, H en el inspector (mismo slot que el botón del panel)
        for name, value in (("L", "254"), ("B", "25.4"), ("H", "25.4")):
            result = window.inspector.apply_document_parameter(name, value)
            self.assertTrue(result["ok"], result["error"])

        golden = viga.build_viga_document()
        golden_hash = geometry_hash(golden[0], kernel)
        self.assertEqual(
            geometry_hash(window.document, kernel), golden_hash
        )

        from hk3d.core.graph import recompute

        report = recompute(window.document, kernel)
        volumes = [
            kernel.volume(result.shape)
            for result in report.values()
            if result.shape is not None and not isinstance(result.shape, (list, tuple))
        ]
        self.assertEqual(len(volumes), 1)
        self.assertAlmostEqual(volumes[0], VIGA_VOLUME, delta=0.1)
        self.assertAlmostEqual(volumes[0], 163870.6, delta=0.1)

        with tempfile.TemporaryDirectory(prefix="hk3d-ui-step-") as tmp:
            path = os.path.join(tmp, "viga.step")
            exported = window.export_step(path)
            self.assertEqual(exported, path)
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 0)


if __name__ == "__main__":
    unittest.main()
