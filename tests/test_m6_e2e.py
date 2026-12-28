# -*- coding: utf-8 -*-
"""Tests de S6 (estrella): G-code de la viga y reporte de overhang a 60°."""

import os
import re
import subprocess
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

EJEMPLO = os.path.join(PROJECT_ROOT, "examples", "viga_m6.py")


class VigaM6EndToEndTest(unittest.TestCase):
    """S6 — `examples/viga_m6.py` encadena STL → imprimibilidad → G-code."""

    @classmethod
    def setUpClass(cls):
        cls.salida = subprocess.run(
            [sys.executable, EJEMPLO],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        cls.texto = cls.salida.stdout + cls.salida.stderr

    def test_script_exits_zero(self):
        self.assertEqual(self.salida.returncode, 0, self.texto[-3000:])
        self.assertIn("M6 VEREDICTO: OK", self.texto)

    def test_reports_no_overhangs_for_the_beam(self):
        self.assertIn("overhangs: 0", self.texto)

    def test_reports_the_60deg_prism_overhang(self):
        self.assertIn(
            "overhang_60deg: detected angle_deg 60.0 area_mm2 25400.0", self.texto
        )

    def test_prints_a_gcode_path_that_exists_and_has_layers(self):
        rutas = re.findall(r"^gcode: (.+)$", self.texto, flags=re.MULTILINE)
        self.assertTrue(rutas, self.texto[-2000:])
        ruta = rutas[-1].strip()
        self.assertTrue(os.path.exists(ruta), ruta)
        self.assertGreater(os.path.getsize(ruta), 0)
        with open(ruta, encoding="utf-8", errors="ignore") as fh:
            contenido = fh.read()
        self.assertIn(";LAYER_CHANGE", contenido)
        self.assertIn("G1", contenido)

    def test_gcode_height_matches_the_beam(self):
        rutas = re.findall(r"^gcode: (.+)$", self.texto, flags=re.MULTILINE)
        self.assertTrue(rutas)
        with open(rutas[-1].strip(), encoding="utf-8", errors="ignore") as fh:
            contenido = fh.read()
        # La Z viaja en líneas propias ("G1 Z0.2"): se sigue la Z corriente y
        # se toma el máximo en los movimientos que extruyen (los de park/end-gcode
        # suben a Z alto sin extruir).
        z_actual = 0.0
        zetas = []
        for linea in contenido.splitlines():
            if not linea.startswith("G1"):
                continue
            coincidencia = re.search(r"Z(-?[0-9.]+)", linea)
            if coincidencia:
                z_actual = float(coincidencia.group(1))
            ext = re.search(r"\bE(-?[0-9.]+)", linea)
            if ext and float(ext.group(1)) > 0.0:
                zetas.append(z_actual)
        self.assertTrue(zetas)
        # La viga de M3 se extruye a lo largo de Z (bbox 25.4 × 25.4 × 254):
        # la altura de capas debe ser su extensión real en Z.
        from examples.viga_m6 import _viga_shape
        from hk3d.kernel import shapes as _shapes
        from hk3d.kernel.occ import OccBackend

        bbox = _shapes.shape_bbox(_viga_shape(OccBackend()))
        altura = bbox[5] - bbox[2]
        self.assertAlmostEqual(max(zetas), altura, delta=0.2)


if __name__ == "__main__":
    unittest.main()
