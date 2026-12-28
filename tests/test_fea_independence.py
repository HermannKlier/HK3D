# -*- coding: utf-8 -*-
"""Tests de S6 (chequeo de independencia de malla con 2 tamaños)."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tests._fea_common import estudio_viga  # noqa: E402


class IndependenciaDeMallaTest(unittest.TestCase):
    """S6 — el estudio reporta h y h/2 con deltas ≤ 10 % y converged."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hk3d-fea-indep-")
        cls.res = estudio_viga(
            workdir=cls.tmp, mesh_size=5.0, mesh_independence=True
        ).run()
        cls.indep = cls.res["verification"]["mesh_independence"]

    def test_reports_the_two_sizes(self):
        self.assertEqual(self.indep["sizes"], [5.0, 2.5])

    def test_deltas_are_within_ten_percent(self):
        self.assertLessEqual(self.indep["delta_u_pct"], 10.0)
        self.assertLessEqual(self.indep["delta_mises_pct"], 10.0)

    def test_converged_is_true(self):
        self.assertTrue(self.indep["converged"])

    def test_fine_mesh_also_matches_navier(self):
        self.assertLess(abs(self.indep["u_fine_mm"] - 0.787) / 0.787, 0.20)

    def test_no_independence_block_when_disabled(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-fea-indep-off-")
        res = estudio_viga(workdir=tmp, mesh_size=8.0, mesh_independence=False).run()
        self.assertNotIn("mesh_independence", res["verification"])


if __name__ == "__main__":
    unittest.main()
