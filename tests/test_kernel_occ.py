# -*- coding: utf-8 -*-
"""Tests del backend OCCT sobre OCP (M2: S7).

Criterios observables: `make_box(254, 25.4, 25.4)` -> volumen 163870.6 mm³
(±0.1) y `validate() is True`; `center_of_mass` = (127.0, 12.7, 12.7) mm;
`boolean("cut", caja 20³, caja 10³ concéntrica)` -> 7000.0 mm³; una operación
que deja un sólido inválido lanza `KernelError` con el nombre de la operación;
`tessellate` devuelve vértices, triángulos y el topo_id de origen por triángulo.
"""

import math
import os
import tempfile
import unittest

from hk3d.core.errors import KernelError
from hk3d.core.topo_id import TopoId
from hk3d.kernel import shapes as shp
from hk3d.kernel.backend import KernelBackend
from hk3d.kernel.occ import OccBackend

FEAT = "cccccccc-0000-4000-8000-00000000000c"


class TestMakeBoxYPropiedades(unittest.TestCase):
    """S7 — caja 254 x 25.4 x 25.4 mm (viga de referencia)."""

    def setUp(self):
        self.kernel = OccBackend()
        self.box = self.kernel.make_box(254.0, 25.4, 25.4)

    def test_volumen_de_la_viga(self):
        self.assertAlmostEqual(self.kernel.volume(self.box), 163870.6, delta=0.1)

    def test_validate_es_true(self):
        self.assertIs(self.kernel.validate(self.box), True)

    def test_center_of_mass(self):
        com = self.kernel.center_of_mass(self.box)
        self.assertEqual(len(com), 3)
        self.assertAlmostEqual(com[0], 127.0, delta=1e-6)
        self.assertAlmostEqual(com[1], 12.7, delta=1e-6)
        self.assertAlmostEqual(com[2], 12.7, delta=1e-6)

    def test_area_y_bounding_box(self):
        # 2*25.4*25.4 (extremos) + 4*254*25.4 (caras laterales)
        esperado = 2 * 25.4 * 25.4 + 4 * 254.0 * 25.4
        self.assertAlmostEqual(self.kernel.area(self.box), esperado, delta=1e-6)
        bbox = self.kernel.bounding_box(self.box)
        esperado_bbox = (0.0, 0.0, 0.0, 254.0, 25.4, 25.4)
        for got, want in zip(bbox, esperado_bbox):
            self.assertAlmostEqual(got, want, delta=1e-6)


class TestBoolean(unittest.TestCase):
    """S7 — boolean('cut', caja 20³, caja 10³ concéntrica) -> 7000.0 mm³."""

    def setUp(self):
        self.kernel = OccBackend()
        self.box = self.kernel.make_box(20.0, 20.0, 20.0)
        self.inner = self.kernel.make_box(10.0, 10.0, 10.0, origin=(5.0, 5.0, 5.0))

    def test_cut(self):
        cut = self.kernel.boolean("cut", self.box, self.inner)
        self.assertAlmostEqual(self.kernel.volume(cut), 7000.0, delta=0.01)
        self.assertIs(self.kernel.validate(cut), True)

    def test_fuse(self):
        corner = self.kernel.make_box(10.0, 10.0, 10.0, origin=(20.0, 0.0, 0.0))
        fused = self.kernel.boolean("fuse", self.box, corner)
        self.assertAlmostEqual(self.kernel.volume(fused), 9000.0, delta=0.01)
        self.assertIs(self.kernel.validate(fused), True)

    def test_common(self):
        common = self.kernel.boolean("common", self.box, self.inner)
        self.assertAlmostEqual(self.kernel.volume(common), 1000.0, delta=0.01)
        self.assertIs(self.kernel.validate(common), True)

    def test_kind_desconocido_es_kernel_error(self):
        with self.assertRaises(KernelError) as ctx:
            self.kernel.boolean("intersect", self.box, self.inner)
        self.assertEqual(ctx.exception.operation, "boolean")


class TestKernelError(unittest.TestCase):
    """S7 — una operación que deja un sólido inválido lanza KernelError."""

    def setUp(self):
        self.kernel = OccBackend()
        self.box = self.kernel.make_box(20.0, 20.0, 20.0)

    def test_fillet_con_radio_imposible_lanza_kernel_error(self):
        # Con radio 15 sobre aristas de 20 mm OCCT devuelve IsDone() pero la
        # geometría resultante no pasa BRepCheck_Analyzer.
        with self.assertRaises(KernelError) as ctx:
            self.kernel.fillet(self.box, None, 15.0)
        exc = ctx.exception
        self.assertEqual(exc.operation, "fillet")
        self.assertTrue(exc.diagnosis)
        self.assertIn("fillet", str(exc))

    def test_radio_negativo_lanza_kernel_error(self):
        with self.assertRaises(KernelError) as ctx:
            self.kernel.fillet(self.box, None, -1.0)
        self.assertEqual(ctx.exception.operation, "fillet")


class TestOperacionesDeModelado(unittest.TestCase):
    """S7 — el resto del protocolo produce sólidos válidos."""

    def setUp(self):
        self.kernel = OccBackend()
        self.box = self.kernel.make_box(20.0, 20.0, 20.0)

    def test_fillet_valido_reduce_el_volumen(self):
        shape = self.kernel.fillet(self.box, None, 2.0)
        self.assertIs(self.kernel.validate(shape), True)
        self.assertLess(self.kernel.volume(shape), 8000.0)
        self.assertGreater(self.kernel.volume(shape), 7700.0)

    def test_chamfer_valido_reduce_el_volumen(self):
        shape = self.kernel.chamfer(self.box, None, 2.0)
        self.assertIs(self.kernel.validate(shape), True)
        self.assertLess(self.kernel.volume(shape), 8000.0)

    def test_shell_quita_la_cara_superior(self):
        top = [
            f
            for f in shp.unique_subshapes(self.box, "face")
            if abs(shp.face_centroid(f)[2] - 20.0) < 1e-6
        ]
        shape = self.kernel.shell(self.box, 2.0, top)
        self.assertIs(self.kernel.validate(shape), True)
        self.assertLess(self.kernel.volume(shape), 8000.0)

    def test_extrude_profile(self):
        shape = self.kernel.extrude_profile([(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)], 5.0)
        self.assertIs(self.kernel.validate(shape), True)
        self.assertAlmostEqual(self.kernel.volume(shape), 500.0, delta=1e-6)

    def test_revolve_profile(self):
        shape = self.kernel.revolve_profile(
            [(5.0, 0.0), (10.0, 0.0), (10.0, 5.0), (5.0, 5.0)]
        )
        self.assertIs(self.kernel.validate(shape), True)
        # 2*pi*centroide_r*area = 2*pi*7.5*25
        self.assertAlmostEqual(self.kernel.volume(shape), 2 * math.pi * 7.5 * 25.0, delta=0.01)

    def test_hole_pasante(self):
        shape = self.kernel.hole(self.box, (10.0, 10.0, 20.0), (0.0, 0.0, -1.0), 6.0, 20.0)
        self.assertIs(self.kernel.validate(shape), True)
        esperado = 8000.0 - math.pi * 3.0 ** 2 * 20.0
        self.assertAlmostEqual(self.kernel.volume(shape), esperado, delta=0.01)

    def test_pattern_lineal(self):
        shape = self.kernel.pattern(self.box, "linear", 3, spacing=30.0, direction=(1.0, 0.0, 0.0))
        self.assertIs(self.kernel.validate(shape), True)
        self.assertAlmostEqual(self.kernel.volume(shape), 3 * 8000.0, delta=0.01)

    def test_mirror(self):
        shape = self.kernel.mirror(self.box, plane_origin=(0.0, 0.0, 0.0), plane_normal=(1.0, 0.0, 0.0))
        self.assertIs(self.kernel.validate(shape), True)
        self.assertAlmostEqual(self.kernel.volume(shape), 8000.0, delta=0.01)
        com = self.kernel.center_of_mass(shape)
        self.assertAlmostEqual(com[0], -10.0, delta=1e-6)

    def test_export_import_step_ida_y_vuelta(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-step-")
        path = os.path.join(tmp, "caja.step")
        self.kernel.export_step(self.box, path)
        self.assertTrue(os.path.exists(path))
        shape = self.kernel.import_step(path)
        self.assertIs(self.kernel.validate(shape), True)
        self.assertAlmostEqual(self.kernel.volume(shape), 8000.0, delta=1e-3)


class TestTessellate(unittest.TestCase):
    """S7 — tessellate devuelve vértices, triángulos y topo_id por triángulo."""

    def setUp(self):
        self.kernel = OccBackend()
        self.box = self.kernel.make_box(20.0, 20.0, 20.0)

    def test_estructura_de_la_teselacion(self):
        tess = self.kernel.tessellate(self.box)
        self.assertIsInstance(tess, shp.Tessellation)
        self.assertTrue(len(tess.vertices) > 0)
        self.assertTrue(len(tess.triangles) > 0)
        self.assertEqual(len(tess.triangles), len(tess.triangle_topo_ids))
        for vertex in tess.vertices:
            self.assertEqual(len(vertex), 3)
            for coord in vertex:
                self.assertIsInstance(coord, float)
        for tri in tess.triangles:
            self.assertEqual(len(tri), 3)
            for index in tri:
                self.assertTrue(0 <= index < len(tess.vertices))
        for topo_id in tess.triangle_topo_ids:
            self.assertIsInstance(topo_id, str)
            self.assertTrue(topo_id)

    def test_caja_tiene_12_triangulos_y_todos_dentro_de_la_caja(self):
        tess = self.kernel.tessellate(self.box)
        self.assertEqual(len(tess.triangles), 12)
        for x, y, z in tess.vertices:
            self.assertTrue(-1e-9 <= x <= 20.0 + 1e-9)
            self.assertTrue(-1e-9 <= y <= 20.0 + 1e-9)
            self.assertTrue(-1e-9 <= z <= 20.0 + 1e-9)

    def test_topo_id_por_triangulo_coincide_con_ids_of(self):
        topo = TopoId()
        topo.register(self.box, FEAT)
        tess = self.kernel.tessellate(self.box, topo=topo)
        ids = set(topo.ids_of(self.box, "face"))
        self.assertEqual(set(tess.triangle_topo_ids), ids)
        self.assertEqual(len(tess.triangle_topo_ids), 12)

    def test_teselacion_determinista(self):
        first = self.kernel.tessellate(self.box)
        second = self.kernel.tessellate(self.kernel.make_box(20.0, 20.0, 20.0))
        self.assertEqual(first.vertices, second.vertices)
        self.assertEqual(first.triangles, second.triangles)
        self.assertEqual(first.triangle_topo_ids, second.triangle_topo_ids)


class TestProtocolo(unittest.TestCase):
    """S7 — el backend concreto cumple el Protocol declarado."""

    OPERACIONES = (
        "make_box",
        "extrude_profile",
        "revolve_profile",
        "fillet",
        "shell",
        "chamfer",
        "boolean",
        "hole",
        "pattern",
        "mirror",
        "validate",
        "volume",
        "center_of_mass",
        "export_step",
        "import_step",
        "tessellate",
        "area",
        "bounding_box",
    )

    def test_backend_declara_las_operaciones(self):
        for name in self.OPERACIONES:
            self.assertTrue(hasattr(KernelBackend, name), name)

    def test_occ_implementa_el_protocolo(self):
        kernel = OccBackend()
        self.assertIsInstance(kernel, KernelBackend)
        for name in self.OPERACIONES:
            self.assertTrue(callable(getattr(kernel, name, None)), name)


if __name__ == "__main__":
    unittest.main()
