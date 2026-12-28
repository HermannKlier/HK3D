# -*- coding: utf-8 -*-
"""Tests de S6 (estrella): ensamble placa+pasador con joint y variante por tabla."""

import os
import re
import subprocess
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples.ensamble_m8 import (  # noqa: E402
    PIN_BASE,
    PIN_VARIANTE,
    armar_ensamble,
    doc_pasador,
    doc_placa,
)
from hk3d.assembly.interference import check as check_interference  # noqa: E402
from hk3d.assembly.solve import solve  # noqa: E402
from hk3d.core.config import ConfigTable  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402

EJEMPLO = os.path.join(PROJECT_ROOT, "examples", "ensamble_m8.py")
INTERFERENCIA_VARIANTE = 128.18  # pi * (5.2^2 - 5.0^2) * 20


class EnsambleBaseTest(unittest.TestCase):
    """S6 — el ensamble base resuelve el joint y no interfiere."""

    @classmethod
    def setUpClass(cls):
        cls.kernel = OccBackend()
        cls.placa = doc_placa()
        cls.ensamble, cls.placa_c, cls.pasador_c = armar_ensamble(
            cls.placa, doc_pasador(PIN_BASE)
        )
        cls.solved = solve(cls.ensamble, cls.kernel)
        cls.interferencia = check_interference(cls.ensamble, cls.kernel)

    def test_joint_resolves_with_expected_poses(self):
        self.assertEqual(self.solved["dof"], 1)
        self.assertLessEqual(self.solved["residual"], 1e-9)
        self.assertEqual(self.solved["unresolved"], [])
        for componente in (self.placa_c.id, self.pasador_c.id):
            self.assertIn(componente, self.solved["placements"])
        colocacion = self.solved["placements"][self.pasador_c.id]
        self.assertAlmostEqual(colocacion.translation[0], 0.0, delta=1e-9)
        self.assertAlmostEqual(colocacion.rotation[2], 0.0, delta=1e-9)

    def test_base_assembly_has_no_interference(self):
        self.assertAlmostEqual(self.interferencia["volume_mm3"], 0.0, delta=0.01)
        self.assertEqual(self.interferencia["interferences"], [])


class EnsambleVarianteTest(unittest.TestCase):
    """S6 — la variante pin_d = 10.4 interfiere 128.18 mm³ sin abortar."""

    def test_variant_reports_128_18_mm3(self):
        kernel = OccBackend()
        tabla = ConfigTable(doc_pasador(), ["pin_d"], [[PIN_BASE], [PIN_VARIANTE]])
        configuraciones = tabla.configurations(kernel)
        self.assertEqual(len(configuraciones), 2)
        self.assertTrue(all(c.recomputed for c in configuraciones))

        volumenes = {}
        for configuracion in configuraciones:
            ensamble, _p, _q = armar_ensamble(doc_placa(), configuracion.document)
            resultado = check_interference(ensamble, kernel)
            volumenes[configuracion.values["pin_d"]] = resultado["volume_mm3"]
        self.assertAlmostEqual(volumenes[PIN_BASE], 0.0, delta=0.01)
        self.assertAlmostEqual(volumenes[PIN_VARIANTE], INTERFERENCIA_VARIANTE, delta=0.01)


class EjemploS6Test(unittest.TestCase):
    """S6 — `examples/ensamble_m8.py` corre e imprime las dos configuraciones."""

    @classmethod
    def setUpClass(cls):
        cls.salida = subprocess.run(
            [sys.executable, EJEMPLO],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=900,
        )
        cls.texto = cls.salida.stdout + cls.salida.stderr

    def test_example_exits_zero_with_verdict(self):
        self.assertEqual(self.salida.returncode, 0, self.texto[-2000:])
        self.assertIn("M8 VEREDICTO: OK", self.texto)

    def test_example_prints_both_configurations(self):
        self.assertIn("pin_d=9.8", self.texto)
        self.assertIn("pin_d=10.4", self.texto)
        encontrado = re.search(r"pin_d=9\.8[^\n]*interference: ([0-9.]+) mm3", self.texto)
        self.assertTrue(encontrado, self.texto)
        self.assertAlmostEqual(float(encontrado.group(1)), 0.0, delta=0.01)
        variante = re.search(r"pin_d=10\.4[^\n]*interference: ([0-9.]+) mm3", self.texto)
        self.assertTrue(variante, self.texto)
        self.assertAlmostEqual(float(variante.group(1)), INTERFERENCIA_VARIANTE, delta=0.01)


if __name__ == "__main__":
    unittest.main()
