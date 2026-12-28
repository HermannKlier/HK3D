# -*- coding: utf-8 -*-
"""Tests de S1 (mallado por subproceso Gmsh CLI) de odd/tasks/hk3d-m5-fea-intencion.md."""

import ast
import os
import subprocess
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d import paths  # noqa: E402
from hk3d.fea import mesher  # noqa: E402
from hk3d.fea.mesher import MesherError, mesh  # noqa: E402


def _step_de_viga(directorio):
    """STEP de la viga 254×25.4×25.4 (largo en X) con el kernel OCCT."""
    from hk3d.kernel.occ import OccBackend

    kernel = OccBackend()
    shape = kernel.make_box(254.0, 25.4, 25.4)
    ruta = os.path.join(directorio, "viga.step")
    kernel.export_step(shape, ruta)
    return ruta


class _FakePaths(object):
    """Contexto: reemplaza `paths.GMSH_BIN` por un binario falso."""

    def __init__(self, binary):
        self.binary = binary

    def __enter__(self):
        self._original = paths.GMSH_BIN
        paths.GMSH_BIN = self.binary
        return self

    def __exit__(self, *exc):
        paths.GMSH_BIN = self._original


class SinGmshEnElCodigoTest(unittest.TestCase):
    """S1 — ningún módulo de hk3d/fea/ importa gmsh (regla de licencia)."""

    def test_feature_package_has_no_gmsh_import(self):
        paquete = os.path.join(PROJECT_ROOT, "hk3d", "fea")
        revisados = 0
        for nombre in sorted(os.listdir(paquete)):
            if not nombre.endswith(".py"):
                continue
            revisados += 1
            with open(os.path.join(paquete, nombre), encoding="utf-8") as fh:
                arbol = ast.parse(fh.read(), filename=nombre)
            for nodo in ast.walk(arbol):
                if isinstance(nodo, ast.Import):
                    for alias in nodo.names:
                        self.assertNotEqual(alias.name.split(".")[0], "gmsh", nombre)
                elif isinstance(nodo, ast.ImportFrom):
                    self.assertNotEqual((nodo.module or "").split(".")[0], "gmsh", nombre)
        self.assertGreater(revisados, 0)

    def test_gmsh_module_is_not_loaded_after_mesh(self):
        codigo = (
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "from hk3d.fea.mesher import mesh\n"
            "import tempfile, os\n"
            "from hk3d.kernel.occ import OccBackend\n"
            "d = tempfile.mkdtemp()\n"
            "k = OccBackend(); k.export_step(k.make_box(254.0, 25.4, 25.4), os.path.join(d, 'viga.step'))\n"
            "mesh(os.path.join(d, 'viga.step'), os.path.join(d, 'viga.inp'), tamano_malla=8.0)\n"
            "print('CARGADO' if 'gmsh' in sys.modules else 'LIMPIO')\n"
        ) % (PROJECT_ROOT,)
        salida = subprocess.run(
            [sys.executable, "-c", codigo], capture_output=True, text=True, timeout=600
        )
        self.assertEqual(salida.returncode, 0, salida.stderr[-2000:])
        self.assertIn("LIMPIO", salida.stdout)
        self.assertNotIn("gmsh", sys.modules)


class MeshInpTest(unittest.TestCase):
    """S1 — el .inp lleva C3D10, los NSET de apoyo y carga y nada de tensión plana."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hk3d-fea-mesh-")
        cls.step = _step_de_viga(cls.tmp)
        cls.inp = os.path.join(cls.tmp, "viga.inp")
        cls.info = mesh(cls.step, cls.inp, tamano_malla=8.0)

    def _texto(self):
        with open(self.inp, encoding="utf-8") as fh:
            return fh.read()

    def test_inp_has_c3d10_elements(self):
        texto = self._texto()
        self.assertIn("*ELEMENT,TYPE=C3D10,ELSET=EALL", texto)
        self.assertEqual(self.info.element_type, "C3D10")
        self.assertGreater(self.info.elements, 100)

    def test_inp_has_support_and_load_nsets(self):
        texto = self._texto()
        self.assertIn("*NSET,NSET=SUPPORT", texto)
        self.assertIn("*NSET,NSET=LOAD", texto)
        self.assertGreater(len(self.info.node_sets["SUPPORT"]), 3)
        self.assertGreater(len(self.info.node_sets["LOAD"]), 3)

    def test_inp_has_no_plane_stress_elements(self):
        texto = self._texto()
        for prohibido in ("CPS", "CPE", "CAX", "TYPE=S", "TYPE=T3D", "TYPE=C3D8"):
            self.assertNotIn(prohibido, texto)

    def test_support_nodes_lie_on_x0_and_load_on_xmax(self):
        from hk3d.fea import mesher as modulo

        with open(self.inp, encoding="utf-8") as fh:
            lineas = fh.read().splitlines()
        xs = {}
        for linea in lineas:
            if linea.startswith("*") or "," not in linea:
                continue
            partes = linea.split(",")
            if len(partes) == 4:
                try:
                    xs[int(partes[0])] = float(partes[1])
                except ValueError:
                    continue
        self.assertTrue(all(abs(xs[i]) < 1e-6 for i in self.info.node_sets["SUPPORT"]))
        self.assertTrue(all(abs(xs[i] - 254.0) < 1e-6 for i in self.info.node_sets["LOAD"]))
        self.assertTrue(modulo.PLANE_TOL > 0)


class MeshErrorTest(unittest.TestCase):
    """S1 — binario ausente o fallido → MesherError con código y salida."""

    def test_missing_binary_raises_mesher_error(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-fea-mesh-err-")
        step = _step_de_viga(tmp)
        with _FakePaths("/nonexistent/gmsh-de-hk3d"):
            with self.assertRaises(MesherError) as cm:
                mesh(step, os.path.join(tmp, "viga.inp"), tamano_malla=8.0)
        self.assertIn("Gmsh", str(cm.exception))

    def test_failing_binary_raises_mesher_error_with_code(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-fea-mesh-err2-")
        step = _step_de_viga(tmp)
        with _FakePaths("/usr/bin/false"):
            with self.assertRaises(MesherError) as cm:
                mesh(step, os.path.join(tmp, "viga.inp"), tamano_malla=8.0)
        mensaje = str(cm.exception)
        self.assertIn("código", mensaje)

    def test_missing_step_raises_mesher_error(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-fea-mesh-err3-")
        with self.assertRaises(MesherError):
            mesher.mesh(os.path.join(tmp, "no-existe.step"), os.path.join(tmp, "x.inp"))


if __name__ == "__main__":
    unittest.main()
