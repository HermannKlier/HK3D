# -*- coding: utf-8 -*-
"""Tests de S7 (idealización automática lámina/viga)."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tests._fea_common import estudio_viga, viga  # noqa: E402

from hk3d.fea import intent  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402


class IdealizeTest(unittest.TestCase):
    """S7 — regla de esbeltez: ≤ 0.2 → viga/lámina; si no, sólido."""

    def test_slender_beam_is_idealized_as_beam(self):
        _, _, _, shape = viga()
        salida = intent.idealize(shape)
        self.assertEqual(salida["idealization"], "beam")
        self.assertAlmostEqual(salida["ratio"], 25.4 / 254.0, places=6)
        self.assertLessEqual(salida["ratio"], 0.2)

    def test_cube_is_solid(self):
        cubo = OccBackend().make_box(20.0, 20.0, 20.0)
        salida = intent.idealize(cubo)
        self.assertEqual(salida["idealization"], "solid")
        self.assertAlmostEqual(salida["ratio"], 1.0, places=6)


class EstudioIdealizadoTest(unittest.TestCase):
    """S7 — la viga se resuelve como viga (≤ 10 % de elementos) y da Navier."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hk3d-fea-ideal-")
        cls.res = estudio_viga(workdir=cls.tmp, idealization="auto").run()

    def test_study_idealizes_as_beam(self):
        self.assertEqual(self.res["idealization"], "beam")
        self.assertEqual(self.res["verification"]["idealization"], "beam")
        self.assertIn("idealization_ratio", self.res["verification"])
        self.assertLessEqual(self.res["idealization_ratio"], 0.2)

    def test_beam_u_max_matches_navier(self):
        self.assertLess(abs(self.res["u_max_mm"] - 0.787) / 0.787, 0.20)

    def test_beam_has_ten_percent_or_fewer_elements_than_solid(self):
        from hk3d.fea import mesher as modulo_mesher

        _, kernel, _, shape = viga()
        step = os.path.join(self.tmp, "viga_solida.step")
        kernel.export_step(shape, step)
        info = modulo_mesher.mesh(step, os.path.join(self.tmp, "solida.inp"), tamano_malla=5.0)
        self.assertLessEqual(self.res["elements"], 0.10 * info.elements)


class EstudioForzadoSolidoTest(unittest.TestCase):
    """S7 — se puede forzar `idealization=\"solid\"` para comparar."""

    def test_forced_solid_runs_as_solid(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-fea-ideal-solid-")
        res = estudio_viga(workdir=tmp, idealization="solid", mesh_size=8.0).run()
        self.assertEqual(res["idealization"], "solid")
        self.assertEqual(res["element_type"], "C3D10")
        self.assertLess(abs(res["u_max_mm"] - 0.787) / 0.787, 0.20)


if __name__ == "__main__":
    unittest.main()
