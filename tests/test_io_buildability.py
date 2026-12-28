# -*- coding: utf-8 -*-
"""Tests del chequeo de imprimibilidad (M6: S2).

Criterios observables de `hk3d/io/buildability.py::check`:
- prisma con una cara inclinada a 60° (respecto de la vertical de construcción)
  de 254×100 mm → exactamente 1 overhang con `angle_deg` 60.0 (±0.1) y
  `area_mm2` 25400.0 (±1 %);
- las caras verticales (90°) y la base apoyada en la placa (0° hacia arriba) no
  generan advertencia;
- placa de 0.6 mm de espesor → `thin_walls` con `min_wall_mm` medido 0.6
  (±0.01) frente al mínimo 1.2 mm;
- cara horizontal con vacío debajo → `bridges` con su área;
- pieza imprimible (caja sobre la placa) → listas vacías.

Depende de: hk3d/io/buildability.py, hk3d/kernel/{occ,shapes}.py y OCP.
"""

import math
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # noqa: E402
from OCP.gp import gp_Pnt, gp_Vec  # noqa: E402

from hk3d.core.graph import recompute  # noqa: E402
from hk3d.io import buildability  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402

#: Cara inclinada del prisma de prueba: 60° respecto de la vertical de
#: construcción (30° respecto del plano de apoyo).
INCLINED_ANGLE_DEG = 60.0
#: Largo de la cara inclinada sobre la pendiente (mm) y largo del prisma (mm).
INCLINED_SLOPE_MM = 100.0
PRISM_LENGTH_MM = 254.0
#: Área esperada de la cara inclinada: 254 × 100 mm.
INCLINED_AREA_MM2 = PRISM_LENGTH_MM * INCLINED_SLOPE_MM


def extrude_xz_profile(points_xz, length, kernel=None):
    """Prisma: perfil (x, z) en el plano XZ extruido `length` mm según +Y."""
    polygon = BRepBuilderAPI_MakePolygon()
    for x, z in points_xz:
        polygon.Add(gp_Pnt(float(x), 0.0, float(z)))
    polygon.Close()
    maker = BRepBuilderAPI_MakeFace(polygon.Wire())
    if not maker.IsDone():
        raise AssertionError("no se pudo construir el perfil del prisma")
    prism = BRepPrimAPI_MakePrism(maker.Face(), gp_Vec(0.0, float(length), 0.0))
    if not prism.IsDone():
        raise AssertionError("no se pudo extruir el prisma")
    shape = prism.Shape()
    if kernel is not None:
        assert kernel.validate(shape), "el prisma de prueba no es una geometría válida"
    return shape


def inclined_prism_shape():
    """Prisma 254 mm de largo con una cara inclinada a 60° de 100 mm de pendiente.

    Sección en XZ (recorrido antihorario): la arista (0, 50) → (86.6, 0) tiene
    longitud 100 mm y normal saliente (-0.5, 0, -0.866), es decir 60° respecto
    de la vertical; su área es 100 × 254 = 25400 mm². El resto de las caras son
    verticales, la superior mira hacia arriba y la base apoya en z = 0.
    """
    slope = INCLINED_SLOPE_MM * math.sin(math.radians(INCLINED_ANGLE_DEG))
    drop = INCLINED_SLOPE_MM * math.cos(math.radians(INCLINED_ANGLE_DEG))
    points = [
        (0.0, 100.0),
        (0.0, drop),
        (slope, 0.0),
        (200.0, 0.0),
        (200.0, 100.0),
    ]
    return extrude_xz_profile(points, PRISM_LENGTH_MM, kernel=OccBackend())


def bridge_shape():
    """Arco ("П") de 100 mm de largo: cara horizontal de 20×100 mm con vacío debajo.

    Sección en XZ: 60 mm de ancho, 40 mm de alto y un vano de 20 mm de ancho por
    20 mm de alto. El techo del vano es una cara horizontal (normal -Z) de
    20 × 100 = 2000 mm² a 20 mm sobre la placa.
    """
    points = [
        (0.0, 0.0),
        (20.0, 0.0),
        (20.0, 20.0),
        (40.0, 20.0),
        (40.0, 0.0),
        (60.0, 0.0),
        (60.0, 40.0),
        (0.0, 40.0),
    ]
    return extrude_xz_profile(points, 100.0, kernel=OccBackend())


class BuildabilityCheckTest(unittest.TestCase):
    """S2 — overhang, pared mínima y puentes sobre geometría real de OCCT."""

    @classmethod
    def setUpClass(cls):
        cls.kernel = OccBackend()

    def test_result_has_the_contract_keys(self):
        shape = self.kernel.make_box(50.0, 50.0, 30.0)
        result = buildability.check(shape)
        for key in ("overhangs", "min_wall_mm", "thin_walls", "bridges"):
            self.assertIn(key, result)

    def test_printable_box_returns_empty_warning_lists(self):
        shape = self.kernel.make_box(50.0, 50.0, 30.0)
        result = buildability.check(shape)
        self.assertEqual(result["overhangs"], [])
        self.assertEqual(result["bridges"], [])
        self.assertEqual(result["thin_walls"], [])
        # pared medida: la caja tiene 30 mm entre tapa y base
        self.assertAlmostEqual(result["min_wall_mm"], 30.0, delta=0.01)

    def test_prism_with_60deg_face_reports_exactly_one_overhang(self):
        shape = inclined_prism_shape()
        result = buildability.check(shape)
        overhangs = result["overhangs"]
        self.assertEqual(len(overhangs), 1, overhangs)
        entry = overhangs[0]
        self.assertAlmostEqual(entry["angle_deg"], 60.0, delta=0.1)
        self.assertAlmostEqual(entry["area_mm2"], INCLINED_AREA_MM2, delta=INCLINED_AREA_MM2 * 0.01)
        self.assertIsInstance(entry["face_ref"], str)
        self.assertTrue(entry["face_ref"])
        # la cara reportada es una cara real del sólido
        tessellation = self.kernel.tessellate(shape)
        self.assertIn(entry["face_ref"], set(tessellation.triangle_topo_ids))

    def test_vertical_walls_and_base_on_the_plate_are_not_overhangs(self):
        shape = inclined_prism_shape()
        result = buildability.check(shape)
        flagged = set(entry["face_ref"] for entry in result["overhangs"])
        self.assertEqual(len(flagged), 1)
        # el prisma tiene 7 caras: 2 tapas, 3 verticales, 1 superior y la inclinada
        faces = self.kernel.tessellate(shape)
        all_refs = set(faces.triangle_topo_ids)
        self.assertEqual(len(all_refs), 7)
        self.assertEqual(len(all_refs - flagged), 6)
        self.assertEqual(result["bridges"], [])

    def test_overhang_threshold_is_configurable(self):
        shape = inclined_prism_shape()
        self.assertEqual(len(buildability.check(shape, max_overhang_deg=45.0)["overhangs"]), 1)
        self.assertEqual(buildability.check(shape, max_overhang_deg=70.0)["overhangs"], [])

    def test_thin_plate_is_reported_as_thin_wall(self):
        shape = self.kernel.make_box(100.0, 100.0, 0.6)
        result = buildability.check(shape, min_wall_mm=1.2)
        self.assertAlmostEqual(result["min_wall_mm"], 0.6, delta=0.01)
        self.assertTrue(result["thin_walls"], "la placa de 0.6 mm debe reportarse")
        thinnest = result["thin_walls"][0]
        self.assertAlmostEqual(thinnest["thickness_mm"], 0.6, delta=0.01)
        self.assertLess(thinnest["thickness_mm"], 1.2)

    def test_thick_plate_has_no_thin_walls(self):
        shape = self.kernel.make_box(100.0, 100.0, 3.0)
        result = buildability.check(shape, min_wall_mm=1.2)
        self.assertAlmostEqual(result["min_wall_mm"], 3.0, delta=0.01)
        self.assertEqual(result["thin_walls"], [])

    def test_thin_wall_threshold_is_configurable(self):
        shape = self.kernel.make_box(100.0, 100.0, 0.6)
        result = buildability.check(shape, min_wall_mm=0.5)
        self.assertAlmostEqual(result["min_wall_mm"], 0.6, delta=0.01)
        self.assertEqual(result["thin_walls"], [])

    def test_horizontal_face_with_void_below_is_reported_as_bridge(self):
        shape = bridge_shape()
        result = buildability.check(shape)
        bridges = result["bridges"]
        self.assertEqual(len(bridges), 1, bridges)
        entry = bridges[0]
        self.assertAlmostEqual(entry["area_mm2"], 20.0 * 100.0, delta=20.0 * 100.0 * 0.01)
        self.assertAlmostEqual(entry["z_mm"], 20.0, delta=0.01)
        tessellation = self.kernel.tessellate(shape)
        self.assertIn(entry["face_ref"], set(tessellation.triangle_topo_ids))

    def test_build_dir_is_honoured(self):
        # la misma caja girada 90° en la consulta: la cara que mira a -Y pasa a
        # ser la base de apoyo y no debe reportarse como overhang
        shape = self.kernel.make_box(20.0, 20.0, 20.0)
        result = buildability.check(shape, build_dir=(0.0, -1.0, 0.0))
        self.assertEqual(result["overhangs"], [])

    def test_beam_document_has_no_overhangs(self):
        import examples.viga_parametrica as viga

        doc, _sketch, extrude = viga.build_viga_document()
        report = recompute(doc, self.kernel)
        shape = report[extrude.id].shape
        result = buildability.check(shape)
        self.assertEqual(result["overhangs"], [])
        self.assertEqual(result["bridges"], [])
        self.assertEqual(result["thin_walls"], [])
        self.assertAlmostEqual(result["min_wall_mm"], 25.4, delta=0.01)


if __name__ == "__main__":
    unittest.main()
