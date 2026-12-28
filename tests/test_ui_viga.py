# -*- coding: utf-8 -*-
"""Tests de S8 (estrella): la viga de M3 se arma con el mouse, sin código.

Criterio observable (odd/tasks/hk3d-m4-ui.md, S8): con la app abierta en un
documento vacío, la secuencia de acciones de UI disparada por sus
`QAction`/slots (las mismas rutas que usa el mouse, en modo `offscreen`)
produce un documento con `geometry_hash` igual al dorado de
`examples/viga_parametrica.py` y volumen 163870.6 mm³ (±0.1), y exporta STEP.

El procedimiento manual (clic a clic) queda escrito en el `## Log` del hito.

Headless: fija `QT_QPA_PLATFORM=offscreen` antes de importar PySide6.
"""

import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples import viga_parametrica as viga  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, geometry_hash  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.ui.app import MainWindow  # noqa: E402

#: Hash dorado del documento viga (croquis + extrude) con el kernel OCCT real.
VIGA_GEOMETRY_HASH = "095668e0ecf128a8eeaece8533a18b792f6ce2369e04c5d9e7eacabc1dd41bb6"
#: Volumen esperado de la viga 254 × 25.4 × 25.4 mm (mm³).
VIGA_VOLUME = 254.0 * 25.4 * 25.4


class VigaWithMouseTest(unittest.TestCase):
    """La secuencia de `QAction`/slots del mouse arma la viga M3."""

    kernel = OccBackend()

    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _window(self):
        window = MainWindow(Document(name="documento vacío"), self.kernel)
        self.addCleanup(window.close)
        return window

    def _armar_viga(self, window):
        """Secuencia equivalente al mouse: croquis → restricciones → extrude → parámetros."""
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
        for name, value in (("L", "254"), ("B", "25.4"), ("H", "25.4")):
            result = window.inspector.apply_document_parameter(name, value)
            self.assertTrue(result["ok"], result.get("error"))
        return window

    def test_ui_actions_build_viga_with_golden_geometry_hash(self):
        window = self._armar_viga(self._window())
        golden_doc = viga.build_viga_document()[0]
        self.assertEqual(
            geometry_hash(window.document, self.kernel),
            geometry_hash(golden_doc, self.kernel),
        )
        self.assertEqual(geometry_hash(window.document, self.kernel), VIGA_GEOMETRY_HASH)

    def test_ui_built_viga_volume_is_163870_6(self):
        window = self._armar_viga(self._window())
        report = recompute(window.document, self.kernel)
        volumes = [
            self.kernel.volume(result.shape)
            for result in report.values()
            if result.shape is not None and not isinstance(result.shape, (list, tuple))
        ]
        self.assertEqual(len(volumes), 1)
        self.assertAlmostEqual(volumes[0], VIGA_VOLUME, delta=0.1)
        self.assertAlmostEqual(volumes[0], 163870.6, delta=0.1)

    def test_ui_built_viga_exports_step_that_reimports_valid(self):
        window = self._armar_viga(self._window())
        with tempfile.TemporaryDirectory(prefix="hk3d-ui-viga-") as tmp:
            path = os.path.join(tmp, "viga.step")
            exported = window.export_step(path)
            self.assertEqual(exported, path)
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 0)
            reimported = self.kernel.import_step(path)
            self.assertTrue(self.kernel.validate(reimported))
            self.assertAlmostEqual(self.kernel.volume(reimported), 163870.6, delta=0.1)


if __name__ == "__main__":
    unittest.main()
