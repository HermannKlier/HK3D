# -*- coding: utf-8 -*-
"""Tests de S2 (joints nativos: revoluta, prismática, cilíndrica) de M8."""

import math
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.assembly.component import Assembly, AssemblyError, Placement  # noqa: E402
from hk3d.assembly.joint import Joint, JointError  # noqa: E402
from hk3d.assembly.solve import solve  # noqa: E402
from tests.test_assembly_component import _doc_caja_centrada  # noqa: E402


def _dos_componentes():
    ensamble = Assembly("articulado")
    ensamble.add_part("caja", _doc_caja_centrada())
    a = ensamble.add_component("caja", Placement(), name="A")
    b = ensamble.add_component("caja", Placement(), name="B")
    ensamble.ground = a.id
    return ensamble, a, b


class RevolutaTest(unittest.TestCase):
    """S2 — revoluta en Z: el ángulo del joint resuelve el placement de B."""

    def test_revolute_45_degrees(self):
        ensamble, a, b = _dos_componentes()
        joint = Joint(type="revolute", a=a.id, b=b.id, axis_direction=(0.0, 0.0, 1.0), value=45.0)
        ensamble.add_joint(joint)
        resultado = solve(ensamble)
        inclinacion = resultado["placements"][b.id]
        self.assertAlmostEqual(inclinacion.rotation[2], 45.0, delta=1e-9)
        self.assertAlmostEqual(inclinacion.rotation[0], 0.0, delta=1e-9)
        self.assertAlmostEqual(inclinacion.rotation[1], 0.0, delta=1e-9)
        self.assertLessEqual(resultado["residual"], 1e-9)
        eje = resultado["joints"][joint.id]["axis_direction"]
        self.assertAlmostEqual(eje[2], 1.0, delta=1e-9)
        self.assertAlmostEqual(eje[0], 0.0, delta=1e-9)

    def test_revolute_dof_is_one(self):
        ensamble, a, b = _dos_componentes()
        ensamble.add_joint(Joint(type="revolute", a=a.id, b=b.id, value=0.0))
        resultado = solve(ensamble)
        self.assertEqual(resultado["dof"], 1)

    def test_single_joint_reports_free_dofs_and_invents_no_pose(self):
        ensamble, a, b = _dos_componentes()
        ensamble.add_joint(Joint(type="revolute", a=a.id, b=b.id, value=0.0))
        resultado = solve(ensamble)
        self.assertEqual(resultado["free_dof"], 5)
        self.assertEqual(resultado["unresolved"], [])
        # Con valor 0 no se inventa pose: B queda igual que A (identidad)
        self.assertAlmostEqual(resultado["placements"][b.id].rotation[2], 0.0, delta=1e-12)
        self.assertAlmostEqual(resultado["placements"][b.id].translation[0], 0.0, delta=1e-12)


class PrismaticaTest(unittest.TestCase):
    """S2 — prismática: 10 mm de deslizamiento sin rotación."""

    def test_prismatic_10mm(self):
        ensamble, a, b = _dos_componentes()
        joint = Joint(type="prismatic", a=a.id, b=b.id, axis_direction=(1.0, 0.0, 0.0), value=10.0)
        ensamble.add_joint(joint)
        resultado = solve(ensamble)
        placement = resultado["placements"][b.id]
        self.assertAlmostEqual(placement.translation[0], 10.0, delta=1e-9)
        self.assertAlmostEqual(placement.translation[1], 0.0, delta=1e-9)
        self.assertAlmostEqual(placement.translation[2], 0.0, delta=1e-9)
        self.assertAlmostEqual(placement.rotation[0], 0.0, delta=1e-9)
        self.assertEqual(resultado["dof"], 1)
        self.assertLessEqual(resultado["residual"], 1e-9)


class CilindricaTest(unittest.TestCase):
    """S2 — cilíndrica: giro + deslizamiento simultáneos, dof == 2."""

    def test_cylindrical_rotates_and_slides(self):
        ensamble, a, b = _dos_componentes()
        joint = Joint(
            type="cylindrical",
            a=a.id,
            b=b.id,
            axis_direction=(0.0, 0.0, 1.0),
            value=30.0,
            sliding=5.0,
        )
        ensamble.add_joint(joint)
        resultado = solve(ensamble)
        placement = resultado["placements"][b.id]
        self.assertAlmostEqual(placement.rotation[2], 30.0, delta=1e-9)
        self.assertAlmostEqual(placement.translation[2], 5.0, delta=1e-9)
        self.assertEqual(resultado["dof"], 2)

    def test_cylindrical_free_dofs(self):
        ensamble, a, b = _dos_componentes()
        ensamble.add_joint(Joint(type="cylindrical", a=a.id, b=b.id))
        self.assertEqual(solve(ensamble)["free_dof"], 4)


class CicloTest(unittest.TestCase):
    """S2 — un ciclo de joints inconsistente lanza AssemblyError con los ids."""

    def test_cycle_raises_assembly_error_naming_components(self):
        ensamble = Assembly("ciclo")
        ensamble.add_part("caja", _doc_caja_centrada())
        a = ensamble.add_component("caja", Placement(), name="A")
        b = ensamble.add_component("caja", Placement(), name="B")
        c = ensamble.add_component("caja", Placement(), name="C")
        ensamble.ground = a.id
        ensamble.add_joint(Joint(type="revolute", a=a.id, b=b.id, value=0.0))
        ensamble.add_joint(Joint(type="revolute", a=b.id, b=c.id, value=0.0))
        ensamble.add_joint(Joint(type="revolute", a=c.id, b=a.id, value=0.0))
        with self.assertRaises(AssemblyError) as cm:
            solve(ensamble)
        mensaje = str(cm.exception)
        for componente in (a.id, b.id, c.id):
            self.assertIn(componente, mensaje)

    def test_unknown_joint_type_raises(self):
        with self.assertRaises(JointError):
            Joint(type="helicoidal", a="a", b="b")


class CadenaTest(unittest.TestCase):
    """S2 — dos joints en cadena (A→B→C) componen los placements."""

    def test_chain_of_two_revolutes(self):
        ensamble = Assembly("cadena")
        ensamble.add_part("caja", _doc_caja_centrada())
        a = ensamble.add_component("caja", Placement(), name="A")
        b = ensamble.add_component("caja", Placement(), name="B")
        c = ensamble.add_component("caja", Placement(), name="C")
        ensamble.ground = a.id
        ensamble.add_joint(Joint(type="revolute", a=a.id, b=b.id, value=30.0))
        ensamble.add_joint(Joint(type="revolute", a=b.id, b=c.id, value=15.0))
        resultado = solve(ensamble)
        self.assertAlmostEqual(resultado["placements"][c.id].rotation[2], 45.0, delta=1e-9)
        self.assertEqual(resultado["dof"], 2)
        self.assertLessEqual(resultado["residual"], 1e-9)


if __name__ == "__main__":
    unittest.main()
