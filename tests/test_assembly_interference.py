# -*- coding: utf-8 -*-
"""Tests de S3 (detección de interferencias) de M8."""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.assembly.component import Assembly, Placement  # noqa: E402
from hk3d.assembly.interference import check  # noqa: E402
from hk3d.core.errors import KernelError  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from tests.test_assembly_component import _croquis_centrado  # noqa: E402


def _doc_cubo(lado=20.0):
    """Documento de un cubo `lado³` apoyado en el origen (z 0..lado)."""
    doc = Document(name="cubo", parameters={"B": lado, "H": lado, "T": lado})
    croquis = doc.add_feature(
        Feature(type="sketch", name="croquis", params=_croquis_centrado(lado, lado))
    )
    doc.add_feature(
        Feature(
            type="extrude",
            name="cubo",
            params={"depth": "T"},
            inputs=[Ref(croquis.id, "profile", "face")],
        )
    )
    return doc


def _ensamble_de_dos(desplazamiento):
    ensamble = Assembly("dos cubos")
    ensamble.add_part("cubo", _doc_cubo(20.0))
    a = ensamble.add_component("cubo", Placement(), name="A")
    b = ensamble.add_component("cubo", Placement(desplazamiento), name="B")
    return ensamble, a, b


class InterferenciaTest(unittest.TestCase):
    """S3 — solapes de 5 mm en un eje → 2000 mm³ con los dos ids."""

    def test_overlap_of_5mm_reports_2000_mm3(self):
        ensamble, a, b = _ensamble_de_dos((15.0, 0.0, 0.0))
        resultado = check(ensamble)
        self.assertEqual(len(resultado["interferences"]), 1)
        interferencia = resultado["interferences"][0]
        self.assertAlmostEqual(interferencia["volume_mm3"], 2000.0, delta=0.01)
        self.assertEqual({interferencia["a"], interferencia["b"]}, {a.id, b.id})
        self.assertAlmostEqual(resultado["volume_mm3"], 2000.0, delta=0.01)

    def test_separated_components_report_no_interference(self):
        ensamble, _a, _b = _ensamble_de_dos((50.0, 0.0, 0.0))
        resultado = check(ensamble)
        self.assertEqual(resultado["interferences"], [])
        self.assertEqual(resultado["volume_mm3"], 0.0)

    def test_touching_components_are_not_interference(self):
        ensamble, _a, _b = _ensamble_de_dos((20.0, 0.0, 0.0))
        resultado = check(ensamble)
        self.assertEqual(resultado["interferences"], [])
        self.assertAlmostEqual(resultado["volume_mm3"], 0.0, delta=1e-9)

    def test_invalid_geometry_raises_kernel_error(self):
        ensamble = Assembly("invalido")
        doc = Document(name="roto", parameters={"B": 10.0, "H": 10.0})
        croquis = doc.add_feature(
            Feature(type="sketch", name="croquis", params=_croquis_centrado(10.0, 10.0))
        )
        # Extrude con profundidad cero: el kernel la rechaza con KernelError
        doc.add_feature(
            Feature(
                type="extrude",
                name="extrude",
                params={"depth": 0.0},
                inputs=[Ref(croquis.id, "profile", "face")],
            )
        )
        ensamble.add_part("roto", doc)
        ensamble.add_component("roto", Placement())
        ensamble.add_component("roto", Placement((1.0, 0.0, 0.0)))
        with self.assertRaises(KernelError):
            check(ensamble)

    def test_check_uses_the_given_kernel(self):
        ensamble, _a, _b = _ensamble_de_dos((15.0, 0.0, 0.0))
        resultado = check(ensamble, kernel=OccBackend())
        self.assertAlmostEqual(resultado["volume_mm3"], 2000.0, delta=0.01)


if __name__ == "__main__":
    unittest.main()
