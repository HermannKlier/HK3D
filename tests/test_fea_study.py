# -*- coding: utf-8 -*-
"""Tests de S2 (`Study` con loads/supports por `Ref`) y S4 (solve por subproceso)."""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tests._fea_common import CENTRO_APOYO, CENTRO_CARGA, estudio_viga, ref_cara, viga  # noqa: E402

from hk3d import paths  # noqa: E402
from hk3d.core.errors import BrokenReference  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.fea.study import UnknownMaterial  # noqa: E402


class StudyVigaTest(unittest.TestCase):
    """S2 — el estudio corre con cargas y apoyos referenciados por `Ref`."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hk3d-fea-study-")
        cls.estudio = estudio_viga(workdir=cls.tmp)
        cls.res = cls.estudio.run()

    def test_result_has_the_contract_keys(self):
        for clave in ("u_max_mm", "mises_max_mpa", "sf", "verification"):
            self.assertIn(clave, self.res)

    def test_refs_resolved_give_the_beam_solution(self):
        # u_max y mises dentro de ±20 % de Navier (0.787 mm / 93.0 MPa)
        self.assertLess(abs(self.res["u_max_mm"] - 0.787) / 0.787, 0.20)
        self.assertLess(abs(self.res["mises_max_mpa"] - 93.0) / 93.0, 0.20)
        self.assertAlmostEqual(self.res["sf"], 250.0 / self.res["mises_max_mpa"], places=6)
        self.assertGreater(self.res["u_max_mm"], 0.0)
        self.assertGreater(self.res["mises_max_mpa"], 0.0)

    def test_run_stores_result_in_the_study(self):
        self.assertIs(self.estudio.result, self.res)
        self.assertEqual(self.res["material"], "A36")


class StudyBrokenRefTest(unittest.TestCase):
    """S2 — `Ref` rota: BrokenReference y no se malla ni se corre ccx."""

    def test_broken_ref_raises_and_does_not_mesh(self):
        doc, kernel, fid, shape = viga()
        apoyo = ref_cara(doc, fid, shape, CENTRO_APOYO)
        rota = Ref(fid, "topo-que-no-existe", "face")
        tmp = tempfile.mkdtemp(prefix="hk3d-fea-broken-")
        from hk3d.fea.study import Study

        estudio = Study(
            doc=doc,
            kernel=kernel,
            feature_ids=[fid],
            loads=[{"type": "force", "ref": rota, "value": 1000.0, "dir": [0, -1, 0]}],
            supports=[{"ref": apoyo, "dofs": [1, 2, 3]}],
            material="A36",
            mesh_size=8.0,
            workdir=tmp,
        )
        llamadas = []
        real = subprocess.run

        def espia(*args, **kwargs):
            llamadas.append(args[0] if args else kwargs.get("args"))
            return real(*args, **kwargs)

        with mock.patch("subprocess.run", side_effect=espia):
            with self.assertRaises(BrokenReference) as cm:
                estudio.run()
        self.assertEqual(cm.exception.topo_id, "topo-que-no-existe")
        self.assertEqual([c for c in llamadas], [])
        self.assertEqual(sorted(os.listdir(tmp)), [])


class StudyMaterialTest(unittest.TestCase):
    """S2 — material fuera de MATERIALES → UnknownMaterial."""

    def test_unknown_material_raises(self):
        estudio = estudio_viga(material="UNOBTAINIUM")
        with self.assertRaises(UnknownMaterial) as cm:
            estudio.run()
        self.assertIn("UNOBTAINIUM", str(cm.exception))


class SolveSubprocessTest(unittest.TestCase):
    """S4 — el solve invoca `ccx` como subproceso con `paths.CCX`."""

    def test_solve_subprocess(self):
        from hk3d.fea import solver as modulo_solver

        tmp = tempfile.mkdtemp(prefix="hk3d-fea-solver-")
        estudio = estudio_viga(workdir=tmp)
        llamadas = []
        real = subprocess.run

        def espia(*args, **kwargs):
            if args and isinstance(args[0], (list, tuple)):
                llamadas.append([str(a) for a in args[0]])
            elif args:
                llamadas.append([str(args[0])])
            return real(*args, **kwargs)

        with mock.patch("subprocess.run", side_effect=espia):
            res = estudio.run()

        ccx = [c for c in llamadas if os.path.basename(c[0]) == "ccx"]
        self.assertEqual(len(ccx), 1, llamadas)
        self.assertEqual(ccx[0][0], str(paths.CCX))
        self.assertGreater(res["u_max_mm"], 0.0)
        self.assertGreater(res["mises_max_mpa"], 0.0)
        self.assertAlmostEqual(res["sf"], 250.0 / res["mises_max_mpa"], places=6)
        self.assertIn("wall_time_s", res)
        self.assertGreaterEqual(res["wall_time_s"], 0.0)
        codigo = open(modulo_solver.__file__, encoding="utf-8").read()
        self.assertIn("pipeline.resolver", codigo)
        self.assertIn("results.max_results", codigo)
        self.assertNotIn("def leer_resultados", codigo)


if __name__ == "__main__":
    unittest.main()
