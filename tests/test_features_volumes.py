# -*- coding: utf-8 -*-
"""Tests de las 9 features base registradas por tipo (M3: S3).

Criterio: los 9 volúmenes exactos de S3 dentro de ±0.01 mm³, los `params`
evaluados como expresión (p. ej. "L/2") y la propagación de `KernelError` ante
una operación inválida del kernel.

Los valores exactos (analíticos) son:
- extrude 254×25.4 a 25.4 mm → 163870.64 (S3 lo muestra como 163870.6);
- revolve perfil 10×20 a 360° → π·10²·20 = 6283.1853;
- fillet cubo 20³, r=2 en una arista de largo 20 → 8000 − 20·(4−π) = 7982.8319;
- shell cubo 20³, espesor 2, cara superior abierta → 3392.0;
- chamfer cubo 20³, chaflán 2 en una arista de largo 20 → 7960.0;
- boolean cut 20³ − 10³ → 7000.0; fuse de dos 10³ contiguas → 2000.0;
- hole placa 50×50×10, Ø10 pasante → 25000 − π·25·10 = 24214.6018;
- pattern placa 100×50×10 con 4 agujeros Ø10 lineales → 46858.4073;
- mirror barra 10×10×30 en un plano lateral → 6000.0.

Depende de: hk3d/features/*, hk3d/core/{graph,model,topo_id}.py y
hk3d/kernel/{occ,shapes}.py.
"""

import math
import unittest

import hk3d.features  # noqa: F401  (registra las 9 features y el croquis)
from hk3d.core.errors import KernelError
from hk3d.core.graph import recompute
from hk3d.core.model import Document, Feature
from hk3d.core.topo_id import Ref
from hk3d.features.base import document_topo
from hk3d.kernel import shapes as shp
from hk3d.kernel.occ import OccBackend

#: Tolerancia de volumen del criterio S3 (mm³).
TOL = 0.01
#: Área que deja de existir por mm de arista al redondear con radio 2 (mm²).
FILLET_SECTION = 4.0 - math.pi


def _whole_ref(feature):
    """`Ref` a la forma completa de una feature (el topo_id no se resuelve)."""
    return Ref(feature_id=feature.id, topo_id="body", kind="face")


def _pick_topo_id(doc, shape, kind, predicate):
    """topo_id de la única sub-forma de `shape` que cumple `predicate`."""
    topo = document_topo(doc)
    ids = topo.ids_of(shape, kind)
    subs = shp.unique_subshapes(shape, kind)
    matches = [topo_id for topo_id, sub in zip(ids, subs) if predicate(sub)]
    if len(matches) != 1:
        raise AssertionError(
            "se esperaba 1 %s con el predicado, se encontraron %d" % (kind, len(matches))
        )
    return matches[0]


class FeatureVolumesTest(unittest.TestCase):
    """S3 — los 9 volúmenes exactos de las features base."""

    def setUp(self):
        self.kernel = OccBackend()

    # ------------------------------------------------------------ helpers --

    def volume(self, doc, feature):
        report = recompute(doc, self.kernel)
        return self.kernel.volume(report[feature.id].shape)

    def box(self, dx, dy, dz, name="caja", parameters=None, origin=(0.0, 0.0)):
        """Documento con una caja dx×dy×dz vía `extrude` de un rectángulo."""
        doc = Document(name=name, parameters=dict(parameters or {}))
        x0, y0 = float(origin[0]), float(origin[1])
        profile = [
            [x0, y0],
            [x0 + dx, y0],
            [x0 + dx, y0 + dy],
            [x0, y0 + dy],
        ]
        feature = doc.add_feature(
            Feature(type="extrude", name="Caja", params={"profile": profile, "depth": dz})
        )
        return doc, feature

    def require_registered(self, doc, feature):
        """Recomputa y devuelve `(shape, report)` de la feature."""
        report = recompute(doc, self.kernel)
        return report[feature.id].shape, report

    # ------------------------------------------------------------ extrude --

    def test_extrude_rectangle_254x25_4_depth_25_4(self):
        doc = Document(name="extrude", parameters={"D": 25.4})
        feature = doc.add_feature(
            Feature(
                type="extrude",
                name="Extrude",
                params={
                    "profile": [[0.0, 0.0], [254.0, 0.0], [254.0, 25.4], [0.0, 25.4]],
                    "depth": "D",
                },
            )
        )
        # S3: 163870.6 mm³ (valor exacto 254*25.4*25.4 = 163870.64).
        self.assertAlmostEqual(self.volume(doc, feature), 163870.64, delta=TOL)

    # ------------------------------------------------------------ revolve --

    def test_revolve_profile_10x20_360_deg(self):
        doc = Document(name="revolve", parameters={"H": 20.0})
        feature = doc.add_feature(
            Feature(
                type="revolve",
                name="Revolve",
                params={
                    "profile": [[0.0, 0.0], [10.0, 0.0], [10.0, 20.0], [0.0, 20.0]],
                    "angle_deg": 360.0,
                },
            )
        )
        self.assertAlmostEqual(self.volume(doc, feature), math.pi * 10.0 ** 2 * 20.0, delta=TOL)

    # ------------------------------------------------------------- fillet --

    def test_fillet_cube_20_radius_2_on_one_edge(self):
        doc, box = self.box(20.0, 20.0, 20.0)
        shape, _ = self.require_registered(doc, box)
        edge_id = _pick_topo_id(
            doc,
            shape,
            "edge",
            lambda e: abs(shp.edge_centroid(e)[0]) < 1e-6
            and abs(shp.edge_centroid(e)[1]) < 1e-6,
        )
        fillet = doc.add_feature(
            Feature(
                type="fillet",
                name="Fillet",
                params={"radius": 2.0},
                inputs=[Ref(box.id, edge_id, "edge")],
            )
        )
        self.assertAlmostEqual(
            self.volume(doc, fillet), 8000.0 - 20.0 * FILLET_SECTION, delta=TOL
        )

    # -------------------------------------------------------------- shell --

    def test_shell_cube_20_thickness_2_top_face_open(self):
        doc, box = self.box(20.0, 20.0, 20.0)
        shape, _ = self.require_registered(doc, box)
        top_id = _pick_topo_id(
            doc, shape, "face", lambda f: abs(shp.face_centroid(f)[2] - 20.0) < 1e-6
        )
        shell = doc.add_feature(
            Feature(
                type="shell",
                name="Shell",
                params={"thickness": 2.0},
                inputs=[Ref(box.id, top_id, "face")],
            )
        )
        self.assertAlmostEqual(self.volume(doc, shell), 3392.0, delta=TOL)

    # ------------------------------------------------------------ chamfer --

    def test_chamfer_cube_20_distance_2_on_one_edge(self):
        doc, box = self.box(20.0, 20.0, 20.0)
        shape, _ = self.require_registered(doc, box)
        edge_id = _pick_topo_id(
            doc,
            shape,
            "edge",
            lambda e: abs(shp.edge_centroid(e)[0]) < 1e-6
            and abs(shp.edge_centroid(e)[1]) < 1e-6,
        )
        chamfer = doc.add_feature(
            Feature(
                type="chamfer",
                name="Chamfer",
                params={"distance": 2.0},
                inputs=[Ref(box.id, edge_id, "edge")],
            )
        )
        self.assertAlmostEqual(self.volume(doc, chamfer), 7960.0, delta=TOL)

    # ------------------------------------------------------------ boolean --

    def test_boolean_cut_20_cube_minus_10_cube(self):
        doc = Document(name="cut")
        outer = doc.add_feature(
            Feature(
                type="extrude",
                name="Caja 20",
                params={
                    "profile": [[0.0, 0.0], [20.0, 0.0], [20.0, 20.0], [0.0, 20.0]],
                    "depth": 20.0,
                },
            )
        )
        inner = doc.add_feature(
            Feature(
                type="extrude",
                name="Caja 10",
                params={
                    "profile": [[5.0, 5.0], [15.0, 5.0], [15.0, 15.0], [5.0, 15.0]],
                    "depth": 10.0,
                },
            )
        )
        cut = doc.add_feature(
            Feature(
                type="boolean",
                name="Cut",
                params={"operation": {"kind": "cut"}},
                inputs=[_whole_ref(outer), _whole_ref(inner)],
            )
        )
        self.assertAlmostEqual(self.volume(doc, cut), 7000.0, delta=TOL)

    def test_boolean_fuse_two_adjacent_10_cubes(self):
        doc = Document(name="fuse")
        left = doc.add_feature(
            Feature(
                type="extrude",
                name="Izquierda",
                params={
                    "profile": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
                    "depth": 10.0,
                },
            )
        )
        right = doc.add_feature(
            Feature(
                type="extrude",
                name="Derecha",
                params={
                    "profile": [[10.0, 0.0], [20.0, 0.0], [20.0, 10.0], [10.0, 10.0]],
                    "depth": 10.0,
                },
            )
        )
        fuse = doc.add_feature(
            Feature(
                type="boolean",
                name="Fuse",
                params={"operation": {"kind": "fuse"}},
                inputs=[_whole_ref(left), _whole_ref(right)],
            )
        )
        self.assertAlmostEqual(self.volume(doc, fuse), 2000.0, delta=TOL)

    # --------------------------------------------------------------- hole --

    def test_hole_plate_50x50x10_diameter_10_through(self):
        doc, plate = self.box(50.0, 50.0, 10.0, name="placa")
        hole = doc.add_feature(
            Feature(
                type="hole",
                name="Hole",
                params={
                    "diameter": 10.0,
                    "through": True,
                    "center": [25.0, 25.0, 10.0],
                    "axis": [0.0, 0.0, -1.0],
                },
                inputs=[_whole_ref(plate)],
            )
        )
        expected = 50.0 * 50.0 * 10.0 - math.pi * 5.0 ** 2 * 10.0
        self.assertAlmostEqual(self.volume(doc, hole), expected, delta=TOL)

    # ------------------------------------------------------------ pattern --

    def test_pattern_plate_with_four_linear_holes(self):
        doc = Document(name="patron")
        plate = doc.add_feature(
            Feature(
                type="extrude",
                name="Placa",
                params={
                    # La placa se extiende a izquierda y derecha del eje Z, donde
                    # nace el cilindro herramienta (perfil de revolución).
                    "profile": [
                        [-10.0, -10.0],
                        [90.0, -10.0],
                        [90.0, 40.0],
                        [-10.0, 40.0],
                    ],
                    "depth": 10.0,
                },
            )
        )
        tool = doc.add_feature(
            Feature(
                type="revolve",
                name="Herramienta",
                params={
                    "profile": [[0.0, -1.0], [5.0, -1.0], [5.0, 11.0], [0.0, 11.0]],
                    "angle_deg": 360.0,
                },
            )
        )
        pattern = doc.add_feature(
            Feature(
                type="pattern",
                name="Patron lineal",
                params={
                    "count": 4,
                    "spacing": 20.0,
                    "direction": [1.0, 0.0, 0.0],
                    "pattern": {"kind": "linear"},
                },
                inputs=[_whole_ref(tool)],
            )
        )
        cut = doc.add_feature(
            Feature(
                type="boolean",
                name="Cut",
                params={"operation": {"kind": "cut"}},
                inputs=[_whole_ref(plate), _whole_ref(pattern)],
            )
        )
        expected = 100.0 * 50.0 * 10.0 - 4.0 * math.pi * 5.0 ** 2 * 10.0
        self.assertAlmostEqual(self.volume(doc, cut), expected, delta=TOL)

    # ------------------------------------------------------------- mirror --

    def test_mirror_bar_10x10x30_in_lateral_plane(self):
        doc, bar = self.box(10.0, 10.0, 30.0, name="barra")
        mirror = doc.add_feature(
            Feature(
                type="mirror",
                name="Mirror",
                params={"plane_origin": [0.0, 0.0, 0.0], "plane_normal": [1.0, 0.0, 0.0]},
                inputs=[_whole_ref(bar)],
            )
        )
        self.assertAlmostEqual(self.volume(doc, mirror), 6000.0, delta=TOL)


class FeatureRulesTest(unittest.TestCase):
    """S3 — reglas transversales: expresiones evaluadas y `KernelError` propagado."""

    def setUp(self):
        self.kernel = OccBackend()

    def test_params_are_expressions_evaluated_against_document_parameters(self):
        doc = Document(name="expresiones", parameters={"L": 254.0, "R": 2.0})
        extrude = doc.add_feature(
            Feature(
                type="extrude",
                name="Extrude",
                params={
                    "profile": [[0.0, 0.0], [25.4, 0.0], [25.4, 25.4], [0.0, 25.4]],
                    "depth": "L/2",
                },
            )
        )
        report = recompute(doc, self.kernel)
        shape = report[extrude.id].shape
        self.assertAlmostEqual(
            self.kernel.volume(shape), 25.4 * 25.4 * 127.0, delta=TOL
        )
        edge_id = _pick_topo_id(
            doc,
            shape,
            "edge",
            lambda e: abs(shp.edge_centroid(e)[0]) < 1e-6
            and abs(shp.edge_centroid(e)[1]) < 1e-6,
        )
        fillet = doc.add_feature(
            Feature(
                type="fillet",
                name="Fillet",
                params={"radius": "L/127"},  # 254/127 = 2 mm
                inputs=[Ref(extrude.id, edge_id, "edge")],
            )
        )
        report = recompute(doc, self.kernel)
        # La arista referenciada es la vertical de largo 127 (el depth "L/2").
        expected = 25.4 * 25.4 * 127.0 - 127.0 * FILLET_SECTION
        self.assertAlmostEqual(
            self.kernel.volume(report[fillet.id].shape), expected, delta=TOL
        )

    def test_invalid_kernel_operation_propagates_kernel_error(self):
        doc = Document(name="extrude invalido")
        doc.add_feature(
            Feature(
                type="extrude",
                name="Extrude",
                params={
                    "profile": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
                    "depth": -1.0,
                },
            )
        )
        with self.assertRaises(KernelError) as cm:
            recompute(doc, self.kernel)
        self.assertEqual(cm.exception.operation, "extrude_profile")

    def test_fillet_radius_that_occt_cannot_build_propagates_kernel_error(self):
        doc = Document(name="fillet invalido")
        box = doc.add_feature(
            Feature(
                type="extrude",
                name="Caja",
                params={
                    "profile": [[0.0, 0.0], [20.0, 0.0], [20.0, 20.0], [0.0, 20.0]],
                    "depth": 20.0,
                },
            )
        )
        report = recompute(doc, self.kernel)
        shape = report[box.id].shape
        edge_id = _pick_topo_id(
            doc,
            shape,
            "edge",
            lambda e: abs(shp.edge_centroid(e)[0]) < 1e-6
            and abs(shp.edge_centroid(e)[1]) < 1e-6,
        )
        doc.add_feature(
            Feature(
                type="fillet",
                name="Fillet",
                params={"radius": 50.0},
                inputs=[Ref(box.id, edge_id, "edge")],
            )
        )
        with self.assertRaises(KernelError):
            recompute(doc, self.kernel)


if __name__ == "__main__":
    unittest.main()
