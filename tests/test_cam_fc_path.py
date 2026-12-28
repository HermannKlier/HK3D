# -*- coding: utf-8 -*-
"""Tests de S4 (M6): CAM con FreeCAD Path por subproceso.

Criterios observables:
- ningún módulo bajo `hk3d/cam/` importa `FreeCAD` (chequeo AST);
- el script que se ejecuta con `freecadcmd` define un `Path::Job` con la pieza,
  el contorno y una operación de perfilado;
- el G-code resultante tiene `G0`/`G1`, altura segura por encima de la pieza,
  avance `F` y husillo `S`;
- si `freecadcmd` falla, se lanza `CamError` con la salida del proceso.

Depende de: hk3d/cam/fc_path.py, hk3d/paths.py, hk3d/kernel/occ.py.
"""

import ast
import os
import re
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from hk3d import paths
from hk3d.cam import fc_path
from hk3d.kernel.occ import OccBackend

#: Dimensiones de la viga (mm).
BEAM_LENGTH = 254.0
BEAM_WIDTH = 25.4
BEAM_HEIGHT = 25.4


def _cam_modules():
    """Todos los `.py` bajo hk3d/cam."""
    cam_dir = Path(fc_path.__file__).resolve().parent
    return sorted(cam_dir.glob("*.py"))


class TestCamLicencia(unittest.TestCase):
    """Chequeo AST: hk3d/cam nunca importa FreeCAD (licencia LGPL)."""

    def test_ningun_modulo_importa_freecad(self):
        modulos = _cam_modules()
        self.assertTrue(modulos, "no se encontraron módulos en hk3d/cam")
        ofensores = []
        for modulo in modulos:
            tree = ast.parse(modulo.read_text(encoding="utf-8"), filename=str(modulo))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.split(".")[0] == "FreeCAD":
                            ofensores.append("%s: import %s" % (modulo.name, alias.name))
                elif isinstance(node, ast.ImportFrom):
                    raiz = (node.module or "").split(".")[0]
                    if raiz == "FreeCAD":
                        ofensores.append("%s: from FreeCAD import ..." % modulo.name)
                elif isinstance(node, ast.Call):
                    func = node.func
                    nombre = getattr(func, "id", None) or getattr(func, "attr", None)
                    if nombre == "__import__" and node.args:
                        arg = node.args[0]
                        if isinstance(arg, ast.Constant) and arg.value == "FreeCAD":
                            ofensores.append("%s: __import__('FreeCAD')" % modulo.name)
        self.assertEqual(ofensores, [], "hk3d/cam importa FreeCAD: %s" % ofensores)


class TestFreeCadPath(unittest.TestCase):
    """S4: G-code de perfilado por `freecadcmd` (subproceso)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hk3d-cam-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_script_define_path_job(self):
        """El script declara pieza, contorno, Path::Job y operación de perfilado."""
        script = fc_path.build_script(
            BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT,
            os.path.join(self.tmp, "viga.gcode"),
        )
        self.assertIn("Path::Feature", script)
        self.assertIn('"Job"', script)
        self.assertIn("Contorno", script)
        self.assertIn("Perfilado", script)
        self.assertIn("M3", script)
        self.assertIn("S", script)

    def test_genera_gcode_de_perfilado(self):
        """El G-code tiene G0/G1, altura segura por encima de la pieza, F y S."""
        gcode_path = os.path.join(self.tmp, "viga_cam.gcode")
        resultado = fc_path.generate_gcode(
            gcode_path, BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT
        )
        self.assertTrue(os.path.isfile(resultado), "no se generó el G-code")
        with open(resultado, "r", encoding="utf-8") as fh:
            gcode = fh.read()
        self.assertGreater(len(gcode), 0, "el G-code está vacío")

        lineas = gcode.splitlines()
        self.assertTrue(any(l.startswith("G0") for l in lineas), "sin G0")
        self.assertTrue(any(l.startswith("G1") for l in lineas), "sin G1")
        self.assertTrue(any(re.search(r"\bF[0-9.]+", l) for l in lineas), "sin avance F")
        self.assertTrue(any(re.search(r"\bS[0-9.]+", l) for l in lineas), "sin husillo S")

        zs = []
        for line in lineas:
            match = re.search(r"\bZ(-?[0-9.]+)", line)
            if match:
                zs.append(float(match.group(1)))
        self.assertTrue(zs, "sin coordenadas Z")
        self.assertGreater(
            max(zs), BEAM_HEIGHT,
            "la altura segura (%.3f) no está por encima de la pieza (%.1f)"
            % (max(zs), BEAM_HEIGHT),
        )

    def test_genera_gcode_desde_shape(self):
        """La variante por shape toma la caja envolvente de la viga."""
        kernel = OccBackend()
        shape = kernel.make_box(BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT)
        gcode_path = os.path.join(self.tmp, "viga_shape.gcode")
        resultado = fc_path.generate_gcode_for_shape(gcode_path, shape)
        self.assertTrue(os.path.isfile(resultado))
        with open(resultado, "r", encoding="utf-8") as fh:
            gcode = fh.read()
        self.assertIn("G0", gcode)
        self.assertIn("G1", gcode)

    def test_freecadcmd_falla_lanza_cam_error(self):
        """Si freecadcmd falla, CamError incluye la salida del proceso."""
        fake = os.path.join(self.tmp, "freecadcmd_roto.sh")
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho boom-fc >&2\nexit 3\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        original = paths.FREECAD_CMD
        paths.FREECAD_CMD = Path(fake)
        try:
            with self.assertRaises(fc_path.CamError) as ctx:
                fc_path.generate_gcode(
                    os.path.join(self.tmp, "x.gcode"),
                    BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT,
                )
            mensaje = str(ctx.exception)
            self.assertIn("boom-fc", mensaje)
            self.assertIn("3", mensaje)
        finally:
            paths.FREECAD_CMD = original

    def test_freecadcmd_inexistente_lanza_cam_error(self):
        """Un freecadcmd inexistente se reporta con CamError nombrando la ruta."""
        original = paths.FREECAD_CMD
        paths.FREECAD_CMD = Path(self.tmp) / "freecadcmd_inexistente"
        try:
            with self.assertRaises(fc_path.CamError) as ctx:
                fc_path.generate_gcode(
                    os.path.join(self.tmp, "y.gcode"),
                    BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT,
                )
            self.assertIn("freecadcmd_inexistente", str(ctx.exception))
        finally:
            paths.FREECAD_CMD = original


if __name__ == "__main__":
    unittest.main()
