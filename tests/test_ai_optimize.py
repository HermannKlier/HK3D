# -*- coding: utf-8 -*-
"""Tests de S4 (optimización parámetros → solve → scipy) de M7."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tests._fea_common import estudio_viga  # noqa: E402

from hk3d.ai.optimize import optimize  # noqa: E402
from hk3d.core.errors import KernelError  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402


class OptimizacionVigaTest(unittest.TestCase):
    """S4 — minimiza volumen con mises_max_mpa ≤ 200 y bounds sobre H."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hk3d-ai-opt-")
        cls.estudio = estudio_viga(
            workdir=cls.tmp, idealization="beam", mesh_size=5.0
        )
        cls.doc = cls.estudio.doc
        cls.volumen_inicial = 254.0 * 25.4 * 25.4
        cls.resultado = optimize(
            cls.doc,
            cls.estudio,
            objective="volume",
            constraints={"mises_max_mpa": 200.0},
            bounds={"H": (8.0, 25.4)},
            max_iter=8,
        )

    def test_solves_do_not_exceed_max_iter(self):
        self.assertLessEqual(self.resultado["solves"], 8)
        self.assertEqual(self.resultado["solves"], len(self.resultado["history"]))

    def test_every_iteration_is_recorded(self):
        self.assertTrue(self.resultado["history"])
        for registro in self.resultado["history"]:
            for clave in ("params", "volume", "u_max_mm", "mises_max_mpa"):
                self.assertIn(clave, registro)

    def test_final_volume_is_smaller_than_initial(self):
        self.assertLess(self.resultado["volume"], self.volumen_inicial)
        self.assertTrue(self.resultado["feasible"])

    def test_final_mises_within_constraint_in_independent_solve(self):
        H = self.resultado["params"]["H"]
        self.assertGreaterEqual(H, 8.0)
        self.assertLessEqual(H, 25.4)
        self.doc.parameters.update(self.resultado["params"])
        recompute(self.doc, self.estudio.kernel)
        final = self.estudio.run()
        self.assertLessEqual(final["mises_max_mpa"], 200.0)
        self.assertAlmostEqual(final["mises_max_mpa"], self.resultado["mises_max_mpa"], places=3)

    def test_returned_params_are_applied_to_the_document(self):
        for nombre, valor in self.resultado["params"].items():
            self.assertAlmostEqual(self.doc.parameters[nombre], valor)


class OptimizacionKernelErrorTest(unittest.TestCase):
    """S4 — un recompute que falla en el loop lanza KernelError con la iteración."""

    def test_kernel_error_names_the_culprit_iteration(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-ai-opt-err-")
        estudio = estudio_viga(workdir=tmp, idealization="beam", mesh_size=5.0)
        with self.assertRaises(KernelError) as cm:
            optimize(
                estudio.doc,
                estudio,
                objective="volume",
                constraints={},
                bounds={"L": (0.0, 0.0)},
                max_iter=2,
            )
        self.assertIn("iteración", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
