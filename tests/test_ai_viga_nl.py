# -*- coding: utf-8 -*-
"""Tests de S5 (estrella): "viga de 300 mm que aguante 2 kN" → features + FEA."""

import os
import re
import subprocess
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples.viga_m7 import traductor  # noqa: E402

EJEMPLO = os.path.join(PROJECT_ROOT, "examples", "viga_m7.py")
FRASE = "viga de 300 mm que aguante 2 kN"
NAVIER_U_MM = 2.59
NAVIER_MISES_MPA = 219.7
VOLUMEN_MM3 = 300.0 * 25.4 * 25.4


class TraductorStubTest(unittest.TestCase):
    """S5 — el traductor determinista no usa red y es estable."""

    def test_translator_is_deterministic_and_local(self):
        primero = traductor(FRASE, None)
        segundo = traductor(FRASE, None)
        self.assertEqual(primero, segundo)
        self.assertEqual(primero["parameters"]["L"], 300.0)
        self.assertEqual(primero["parameters"]["B"], 25.4)
        self.assertEqual(primero["parameters"]["H"], 25.4)
        self.assertEqual([f["type"] for f in primero["features"]], ["sketch", "extrude"])


class VigaLenguajeNaturalTest(unittest.TestCase):
    """S5 — el ejemplo corre, recomputa y el estudio pasa contra Navier."""

    @classmethod
    def setUpClass(cls):
        cls.salida = subprocess.run(
            [sys.executable, EJEMPLO, FRASE],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=900,
        )
        cls.texto = cls.salida.stdout + cls.salida.stderr

    def _numero(self, patron):
        coincidencia = re.search(patron, self.texto, flags=re.MULTILINE)
        self.assertTrue(coincidencia, self.texto[-2000:])
        return float(coincidencia.group(1))

    def test_example_exits_zero_with_verdict(self):
        self.assertEqual(self.salida.returncode, 0, self.texto[-3000:])
        self.assertIn("M7 VEREDICTO: OK", self.texto)

    def test_document_recomputes(self):
        self.assertIn("recompute ok", self.texto)

    def test_volume_is_the_300mm_beam(self):
        self.assertAlmostEqual(self._numero(r"^volumen_mm3 ([0-9.]+)"), VOLUMEN_MM3, delta=1.0)

    def test_u_max_within_twenty_percent_of_navier(self):
        u_max = self._numero(r"^u_max_mm ([0-9.]+)")
        self.assertLessEqual(abs(u_max - NAVIER_U_MM), 0.20 * NAVIER_U_MM)

    def test_mises_within_twenty_percent_of_navier(self):
        mises = self._numero(r"^mises_max_mpa ([0-9.]+)")
        self.assertLessEqual(abs(mises - NAVIER_MISES_MPA), 0.20 * NAVIER_MISES_MPA)

    def test_safety_factor_is_at_least_one(self):
        sf = self._numero(r"^sf ([0-9.]+)")
        self.assertGreaterEqual(sf, 1.0)
        self.assertAlmostEqual(sf, 250.0 / NAVIER_MISES_MPA, delta=0.1)

    def test_analytic_verification_is_ok(self):
        self.assertIn("verificacion_ok True", self.texto)


if __name__ == "__main__":
    unittest.main()
