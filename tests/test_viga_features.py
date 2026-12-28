# -*- coding: utf-8 -*-
"""Tests de la viga de M1 modelada 100 % con el grafo de features (M3: S6).

Criterios observables:
- `.venv/bin/python examples/viga_parametrica.py` termina con código 0 e imprime
  `vol_mm3 163870.6` y `step_roundtrip ok`;
- el documento viga (croquis restringido 25.4×25.4 + `extrude` de 254 mm;
  parámetros L, B, H) recomputa con volumen 163870.64 mm³ (±0.1) y su
  `geometry_hash` es el dorado propio de la viga, medido con `OccBackend`;
- el documento es paramétrico: cambiar `L` cambia el volumen y el hash.

Depende de: examples/viga_parametrica.py, hk3d/features/*, hk3d/sketch/*,
hk3d/core/{graph,model}.py y hk3d/kernel/occ.py.
"""

import os
import subprocess
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples import viga_parametrica as viga  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import geometry_hash  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402

#: Volumen de la viga 254 × 25.4 × 25.4 mm (mm³).
VIGA_VOLUME = 254.0 * 25.4 * 25.4

#: Hash geométrico dorado del documento viga (croquis + extrude) medido con
#: `OccBackend`. No es `GOLDEN_BOX_HASH_OCC` de tests/test_core_hash.py porque
#: aquel se midió con un único impl "box" (caja 254×25.4×25.4 a lo largo de X)
#: y esta viga extruye el cuadrado 25.4×25.4 a lo largo de Z.
VIGA_GEOMETRY_HASH = "095668e0ecf128a8eeaece8533a18b792f6ce2369e04c5d9e7eacabc1dd41bb6"


class VigaDocumentTest(unittest.TestCase):
    """S6 — documento viga con croquis restringido + `extrude`."""

    def setUp(self):
        self.kernel = OccBackend()
        self.doc, self.sketch, self.extrude = viga.build_viga_document()

    def test_document_has_the_sketch_and_extrude_features_with_L_B_H(self):
        self.assertEqual([f.type for f in self.doc.features.values()], ["sketch", "extrude"])
        self.assertEqual(set(self.doc.parameters), {"L", "B", "H"})
        self.assertEqual(self.doc.parameters["L"], 254.0)
        self.assertEqual(self.doc.parameters["B"], 25.4)
        self.assertEqual(self.doc.parameters["H"], 25.4)
        self.assertEqual(viga.MATERIAL, "A36")

    def test_sketch_is_fully_constrained_and_closed(self):
        report = recompute(self.doc, self.kernel)
        meta = report[self.sketch.id].meta
        self.assertTrue(meta["converged"])
        self.assertEqual(meta["dof"], 0)
        self.assertEqual(len(meta["profile"]), 4)

    def test_recomputed_volume_is_the_beam_of_M1(self):
        report = recompute(self.doc, self.kernel)
        volume = self.kernel.volume(report[self.extrude.id].shape)
        self.assertAlmostEqual(volume, VIGA_VOLUME, delta=0.1)
        self.assertAlmostEqual(volume, 163870.6, delta=0.1)

    def test_geometry_hash_matches_the_measured_golden_constant(self):
        self.assertEqual(geometry_hash(self.doc, self.kernel), VIGA_GEOMETRY_HASH)

    def test_geometry_hash_is_stable_across_recomputes(self):
        h1 = geometry_hash(self.doc, self.kernel)
        h2 = geometry_hash(self.doc, self.kernel)
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)

    def test_document_is_parametric_in_L(self):
        base_hash = geometry_hash(self.doc, self.kernel)
        self.doc.parameters["L"] = 300.0
        report = recompute(self.doc, self.kernel)
        volume = self.kernel.volume(report[self.extrude.id].shape)
        self.assertAlmostEqual(volume, 300.0 * 25.4 * 25.4, delta=0.1)
        self.assertNotEqual(geometry_hash(self.doc, self.kernel), base_hash)


class VigaExampleScriptTest(unittest.TestCase):
    """S6 — el ejemplo corre como script y reporta volumen y roundtrip STEP."""

    def test_script_exits_zero_and_prints_volume_and_step_roundtrip(self):
        proc = subprocess.run(
            [sys.executable, os.path.join("examples", "viga_parametrica.py")],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=600,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("vol_mm3 163870.6", proc.stdout)
        self.assertIn("step_roundtrip ok", proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
