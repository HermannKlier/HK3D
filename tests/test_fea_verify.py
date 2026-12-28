# -*- coding: utf-8 -*-
"""Tests de S5 (reporte de SF con verificación analítica de viga/lámina)."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tests._fea_common import estudio_viga  # noqa: E402

from hk3d.fea import verify as modulo_verify  # noqa: E402
from hk3d.fea.verify import navier_cantilever, verify  # noqa: E402

VIGA = dict(largo=254.0, ancho=25.4, alto=25.4, carga=1000.0, E=200000.0, fy=250.0)


class NavierTest(unittest.TestCase):
    """S5 — la fórmula de Navier da los valores de la viga M1."""

    def test_navier_values_for_the_beam(self):
        datos = navier_cantilever(**VIGA)
        self.assertAlmostEqual(datos["delta_navier_mm"], 0.787, delta=0.001)
        self.assertAlmostEqual(datos["sigma_navier_mpa"], 93.0, delta=0.1)
        self.assertAlmostEqual(datos["sf_navier"], 250.0 / 93.0, delta=0.01)


class VerifyTest(unittest.TestCase):
    """S5 — ok cuando cierra ±20 %; si no, advertencia con los tres datos."""

    def test_verify_ok_with_beam_numbers(self):
        salida = verify({"u_max_mm": 0.790, "mises_max_mpa": 100.12}, **VIGA)
        self.assertTrue(salida["ok"])
        self.assertEqual(salida["warnings"], [])
        self.assertAlmostEqual(salida["delta_navier_mm"], 0.787, delta=0.001)
        self.assertAlmostEqual(salida["sigma_navier_mpa"], 93.0, delta=0.1)
        self.assertLess(salida["dev_u_pct"], 20.0)
        self.assertLess(salida["dev_mises_pct"], 20.0)

    def test_verify_flags_out_of_tolerance_with_all_numbers(self):
        salida = verify({"u_max_mm": 1.9, "mises_max_mpa": 100.12}, **VIGA)
        self.assertFalse(salida["ok"])
        self.assertTrue(salida["warnings"])
        texto = " ".join(salida["warnings"])
        self.assertIn("analítico", texto)
        self.assertIn("numérico", texto)
        self.assertIn("%", texto)
        self.assertIn("1.9", texto)

    def test_verify_tolerance_is_configurable(self):
        salida = verify({"u_max_mm": 0.790, "mises_max_mpa": 100.12}, tolerancia=0.001, **VIGA)
        self.assertFalse(salida["ok"])


class VerifyDesdeLaApiTest(unittest.TestCase):
    """S5 — el estudio desde la API trae el bloque `verification` completo."""

    def test_study_result_carries_verification(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-fea-verify-")
        res = estudio_viga(workdir=tmp).run()
        verificacion = res["verification"]
        self.assertTrue(verificacion["ok"], verificacion["warnings"])
        self.assertIn("delta_navier_mm", verificacion)
        self.assertIn("sigma_navier_mpa", verificacion)
        self.assertIn("dev_u_pct", verificacion)
        self.assertIn("dev_mises_pct", verificacion)
        self.assertLess(verificacion["dev_u_pct"], 20.0)
        self.assertLess(verificacion["dev_mises_pct"], 20.0)
        self.assertAlmostEqual(res["sf"], 250.0 / res["mises_max_mpa"], places=6)
        self.assertGreater(res["sf"], 2.0)
        self.assertLess(res["sf"], 3.5)
        self.assertTrue(hasattr(modulo_verify, "TOLERANCIA"))


if __name__ == "__main__":
    unittest.main()
