# -*- coding: utf-8 -*-
"""Tests de naming persistente `TopoId` (M2: S3 y S4).

S3 — referencias estables al cambiar aguas arriba (TNP): los 3 casos de
renombrado (face split, face merge, edge reindex) cambian la geometría aguas
arriba y verifican que la `Ref` sigue resolviendo a la misma sub-forma física
(área y centro de masa dentro de tolerancia) sin edición manual.
S4 — referencia rota explícita: toda ausencia o empate lanza `BrokenReference`
con feature_id, topo_id, kind y reason; nunca una selección silenciosa.
"""

import unittest

from hk3d.core.errors import BrokenReference
from hk3d.core.topo_id import KINDS, Ref, TopoId
from hk3d.kernel import shapes as shp
from hk3d.kernel.occ import OccBackend

FEAT_A = "aaaaaaaa-0000-4000-8000-00000000000a"
FEAT_B = "bbbbbbbb-0000-4000-8000-00000000000b"


def _pick(topo, shape, kind, predicate):
    """Devuelve (topo_id, subshape) de la única sub-forma que cumple el predicado."""
    ids = topo.ids_of(shape, kind)
    subs = shp.unique_subshapes(shape, kind)
    matches = [(i, s) for i, s in zip(ids, subs) if predicate(s)]
    if len(matches) != 1:
        raise AssertionError(
            "se esperaba exactamente 1 %s, se encontraron %d" % (kind, len(matches))
        )
    return matches[0]


def _top_face(topo, shape, feature_id):
    return _pick(topo, shape, "face", lambda f: abs(shp.face_centroid(f)[2] - 20.0) < 1e-6)


def _face_at_y(topo, shape, y, z=20.0):
    def pred(f):
        c = shp.face_centroid(f)
        return abs(c[1] - y) < 1e-6 and abs(c[2] - z) < 1e-6

    return _pick(topo, shape, "face", pred)


def _edge_with_endpoints(topo, shape, p0, p1):
    def pred(e):
        a, b = shp.edge_endpoints(e)
        return (
            shp.point_distance(a, p0) < 1e-6 and shp.point_distance(b, p1) < 1e-6
        ) or (shp.point_distance(a, p1) < 1e-6 and shp.point_distance(b, p0) < 1e-6)

    return _pick(topo, shape, "edge", pred)


class TestRef(unittest.TestCase):
    """`Ref` es una referencia inmutable y validada a una sub-forma."""

    def test_ref_es_frozen_y_comparable(self):
        ref = Ref(feature_id=FEAT_A, topo_id="t1", kind="face")
        self.assertEqual(ref, Ref(FEAT_A, "t1", "face"))
        self.assertEqual(hash(ref), hash(Ref(FEAT_A, "t1", "face")))
        with self.assertRaises(Exception):
            ref.topo_id = "t2"

    def test_ref_kind_invalido_es_error(self):
        with self.assertRaises(ValueError):
            Ref(feature_id=FEAT_A, topo_id="t1", kind="solid")

    def test_ref_kinds_validos(self):
        self.assertEqual(KINDS, ("face", "edge", "vertex"))
        for kind in KINDS:
            self.assertEqual(Ref(FEAT_A, "t", kind).kind, kind)


class TestTopoIdRegistro(unittest.TestCase):
    """`register` / `ids_of`: un id por sub-forma, deterministas y sin duplicados."""

    def setUp(self):
        self.kernel = OccBackend()
        self.topo = TopoId()
        self.box = self.kernel.make_box(20.0, 20.0, 20.0)

    def test_ids_of_un_id_por_subforma(self):
        self.topo.register(self.box, FEAT_A)
        expectations = {"face": 6, "edge": 12, "vertex": 8}
        for kind, count in expectations.items():
            ids = self.topo.ids_of(self.box, kind)
            self.assertEqual(len(ids), count, kind)
            self.assertEqual(len(set(ids)), count, kind)
            self.assertTrue(all(isinstance(i, str) and i for i in ids))

    def test_ids_estables_al_registrar_la_misma_geometria(self):
        self.topo.register(self.box, FEAT_A)
        first = list(self.topo.ids_of(self.box, "face"))
        other = TopoId()
        box2 = self.kernel.make_box(20.0, 20.0, 20.0)
        other.register(box2, FEAT_A)
        self.assertEqual(first, other.ids_of(box2, "face"))

    def test_ids_incorporan_procedencia(self):
        self.topo.register(self.box, FEAT_A)
        for topo_id in self.topo.ids_of(self.box, "face"):
            self.assertIn(FEAT_A, topo_id)


class TestTopoIdFaceSplit(unittest.TestCase):
    """S3 — face split: la cara superior 20x20 se parte en dos fragmentos."""

    def setUp(self):
        self.kernel = OccBackend()
        self.topo = TopoId()
        self.box = self.kernel.make_box(20.0, 20.0, 20.0)
        self.topo.register(self.box, FEAT_A)
        self.top_id, top_face = _top_face(self.topo, self.box, FEAT_A)
        self.assertAlmostEqual(shp.face_area(top_face), 400.0, delta=0.01)

    def test_split_dominante_resuelve_a_la_cara_de_300(self):
        # Partición 20x15 (300 mm²) + 20x5 (100 mm²) de la cara superior.
        split = self.kernel.boolean(
            "fuse",
            self.kernel.make_box(20.0, 15.0, 20.0),
            self.kernel.make_box(20.0, 5.0, 20.0, origin=(0.0, 15.0, 0.0)),
        )
        self.topo.register(split, FEAT_B)
        ref = Ref(feature_id=FEAT_A, topo_id=self.top_id, kind="face")
        resolved = self.topo.resolve(ref.feature_id, ref.topo_id)
        self.assertAlmostEqual(shp.face_area(resolved), 300.0, delta=0.01)
        cx, cy, cz = shp.face_centroid(resolved)
        self.assertAlmostEqual(cx, 10.0, delta=1e-6)
        self.assertAlmostEqual(cy, 7.5, delta=1e-6)
        self.assertAlmostEqual(cz, 20.0, delta=1e-6)

    def test_split_en_partes_iguales_es_ambiguous(self):
        # Partición 20x10 + 20x10: ninguna mitad es dominante (ambas = 50 %).
        split = self.kernel.boolean(
            "fuse",
            self.kernel.make_box(20.0, 10.0, 20.0),
            self.kernel.make_box(20.0, 10.0, 20.0, origin=(0.0, 10.0, 0.0)),
        )
        self.topo.register(split, FEAT_B)
        with self.assertRaises(BrokenReference) as ctx:
            self.topo.resolve(FEAT_A, self.top_id)
        self.assertEqual(ctx.exception.reason, "ambiguous")
        self.assertEqual(ctx.exception.kind, "face")


class TestTopoIdFaceMerge(unittest.TestCase):
    """S3 — face merge: al quitar la división, dos caras de 20x10 son una de 20x20."""

    def setUp(self):
        self.kernel = OccBackend()
        self.topo = TopoId()
        # Estado inicial: caja 20x20x20 partida en dos mitades de 20x10 en la cara superior.
        self.split = self.kernel.boolean(
            "fuse",
            self.kernel.make_box(20.0, 10.0, 20.0),
            self.kernel.make_box(20.0, 10.0, 20.0, origin=(0.0, 10.0, 0.0)),
        )
        self.topo.register(self.split, FEAT_A)
        self.id_a, self.face_a = _face_at_y(self.topo, self.split, 5.0)
        self.id_b, self.face_b = _face_at_y(self.topo, self.split, 15.0)
        self.assertAlmostEqual(shp.face_area(self.face_a), 200.0, delta=0.01)
        self.assertAlmostEqual(shp.face_area(self.face_b), 200.0, delta=0.01)

    def test_merge_resuelve_a_la_cara_fusionada_de_400(self):
        merged = self.kernel.make_box(20.0, 20.0, 20.0)
        self.topo.register(merged, FEAT_B)
        for topo_id in (self.id_a, self.id_b):
            resolved = self.topo.resolve(FEAT_A, topo_id)
            self.assertAlmostEqual(shp.face_area(resolved), 400.0, delta=0.01)
            cx, cy, cz = shp.face_centroid(resolved)
            self.assertAlmostEqual(cx, 10.0, delta=1e-6)
            self.assertAlmostEqual(cy, 10.0, delta=1e-6)
            self.assertAlmostEqual(cz, 20.0, delta=1e-6)

    def test_merge_ids_of_devuelve_un_unico_id_para_la_cara_fusionada(self):
        merged = self.kernel.make_box(20.0, 20.0, 20.0)
        self.topo.register(merged, FEAT_B)
        ids = self.topo.ids_of(merged, "face")
        self.assertEqual(len(ids), 6)
        self.assertEqual(len(set(ids)), 6)
        top_ids = [
            i
            for i, f in zip(self.topo.ids_of(merged, "face"), shp.unique_subshapes(merged, "face"))
            if abs(shp.face_centroid(f)[2] - 20.0) < 1e-6
        ]
        self.assertEqual(len(top_ids), 1)
        self.assertAlmostEqual(
            shp.face_area(self.topo.resolve(FEAT_B, top_ids[0])), 400.0, delta=0.01
        )


class TestTopoIdEdgeReindex(unittest.TestCase):
    """S3 — arista reindexada: resuelve por puntos extremos y tipo de curva."""

    def setUp(self):
        self.kernel = OccBackend()
        self.topo = TopoId()
        self.box = self.kernel.make_box(20.0, 20.0, 10.0)
        self.topo.register(self.box, FEAT_A)
        self.edge_id, self.edge = _edge_with_endpoints(
            self.topo, self.box, (0.0, 0.0, 0.0), (0.0, 0.0, 10.0)
        )

    def test_arista_reindexada_resuelve_a_los_mismos_extremos(self):
        # Una muesca en la esquina opuesta agrega aristas y reordena los índices
        # (de 12 a 21 aristas), pero deja intacta la arista vertical en (0, 0).
        notched = self.kernel.boolean(
            "cut",
            self.box,
            self.kernel.make_box(5.0, 5.0, 5.0, origin=(15.0, 15.0, 0.0)),
        )
        self.topo.register(notched, FEAT_B)
        self.assertEqual(len(self.topo.ids_of(self.box, "edge")), 12)
        self.assertGreater(len(self.topo.ids_of(notched, "edge")), 12)
        resolved = self.topo.resolve(FEAT_A, self.edge_id)
        p0, p1 = shp.edge_endpoints(resolved)
        self.assertLess(shp.point_distance(p0, (0.0, 0.0, 0.0)), 1e-6)
        self.assertLess(shp.point_distance(p1, (0.0, 0.0, 10.0)), 1e-6)
        self.assertEqual(shp.curve_form(resolved), "line")
        self.assertAlmostEqual(shp.edge_length(resolved), 10.0, delta=1e-6)

    def test_arista_con_longitud_dentro_de_tolerancia_resuelve_por_firma(self):
        # La caja crece 0.02 mm: la arista no conserva la firma exacta (nuevo id)
        # pero su longitud está dentro de ±0.5 %, así que resuelve por firma.
        taller = self.kernel.make_box(20.0, 20.0, 10.02)
        self.topo.register(taller, FEAT_B)
        resolved = self.topo.resolve(FEAT_A, self.edge_id)
        p0, p1 = shp.edge_endpoints(resolved)
        self.assertLess(shp.point_distance(p0, (0.0, 0.0, 0.0)), 1e-6)
        self.assertLess(shp.point_distance(p1, (0.0, 0.0, 10.02)), 1e-6)
        self.assertEqual(shp.curve_form(resolved), "line")

    def test_arista_con_extremos_iguales_y_otra_curva_resuelve_por_extremos(self):
        # Regla (e): mismos puntos extremos y mismo tipo de curva. Dos arcos
        # con los mismos extremos difieren > 0.5 % de longitud, así que la regla
        # de firma no aplica y resuelve la regla de arista reindexada.
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.GC import GC_MakeArcOfCircle
        from OCP.gp import gp_Pnt

        def arc(point):
            curve = GC_MakeArcOfCircle(
                gp_Pnt(0.0, 0.0, 0.0), gp_Pnt(*point), gp_Pnt(10.0, 0.0, 0.0)
            ).Value()
            return BRepBuilderAPI_MakeEdge(curve).Edge()

        topo = TopoId()
        arc_a = arc((5.0, 5.0, 0.0))
        topo.register(arc_a, FEAT_A)
        arc_id = topo.ids_of(arc_a, "edge")[0]
        arc_b = arc((5.0, 1.0, 0.0))
        topo.register(arc_b, FEAT_B)
        resolved = topo.resolve(FEAT_A, arc_id)
        p0, p1 = shp.edge_endpoints(resolved)
        self.assertLess(shp.point_distance(p0, (0.0, 0.0, 0.0)), 1e-6)
        self.assertLess(shp.point_distance(p1, (10.0, 0.0, 0.0)), 1e-6)
        self.assertEqual(shp.curve_form(resolved), "circle")
        self.assertAlmostEqual(shp.edge_length(resolved), shp.edge_length(arc_b), delta=1e-6)


class TestTopoIdVertices(unittest.TestCase):
    """Proveniencia exacta para vértices y no coincidencia silenciosa."""

    def test_vertice_resuelve_tras_registrar_la_misma_geometria(self):
        kernel = OccBackend()
        topo = TopoId()
        box = kernel.make_box(20.0, 20.0, 20.0)
        topo.register(box, FEAT_A)
        vertex_id, vertex = _pick(
            topo,
            box,
            "vertex",
            lambda v: shp.point_distance(shp.vertex_point(v), (20.0, 20.0, 20.0)) < 1e-6,
        )
        box2 = kernel.make_box(20.0, 20.0, 20.0)
        topo.register(box2, FEAT_B)
        resolved = topo.resolve(FEAT_A, vertex_id)
        self.assertLess(
            shp.point_distance(shp.vertex_point(resolved), shp.vertex_point(vertex)), 1e-6
        )


class TestBrokenReference(unittest.TestCase):
    """S4 — ninguna ausencia ni empate se resuelve en silencio."""

    def setUp(self):
        self.kernel = OccBackend()
        self.topo = TopoId()
        self.box = self.kernel.make_box(20.0, 20.0, 20.0)
        self.topo.register(self.box, FEAT_A)
        self.top_id, _ = _top_face(self.topo, self.box, FEAT_A)

    def test_broken_reference_por_id_desconocido(self):
        with self.assertRaises(BrokenReference) as ctx:
            self.topo.resolve(FEAT_A, "no-existe")
        exc = ctx.exception
        self.assertEqual(exc.reason, "not_found")
        self.assertEqual(exc.feature_id, FEAT_A)
        self.assertEqual(exc.topo_id, "no-existe")
        self.assertEqual(exc.kind, "face")

    def test_broken_reference_al_eliminar_la_feature_que_creaba_la_cara(self):
        # Escenario de recompute sin la feature A: el registro vigente solo tiene B.
        otro = TopoId()
        sustituto = self.kernel.make_box(50.0, 50.0, 50.0)
        otro.register(sustituto, FEAT_B)
        with self.assertRaises(BrokenReference) as ctx:
            otro.resolve(FEAT_A, self.top_id)
        exc = ctx.exception
        self.assertEqual(exc.reason, "not_found")
        self.assertEqual(exc.feature_id, FEAT_A)
        self.assertEqual(exc.topo_id, self.top_id)
        self.assertIn(FEAT_A, str(exc))
        self.assertIn(self.top_id, str(exc))

    def test_broken_reference_no_entrega_shape_sustituto(self):
        # Un cilindro ocupa el lugar de la caja: ninguna cara coincide y la
        # resolución debe fallar en vez de devolver una cara parecida.
        cilindro = self.kernel.revolve_profile(
            [(5.0, 0.0), (10.0, 0.0), (10.0, 20.0), (5.0, 20.0)]
        )
        self.topo.register(cilindro, FEAT_B)
        with self.assertRaises(BrokenReference) as ctx:
            self.topo.resolve(FEAT_A, self.top_id)
        self.assertEqual(ctx.exception.reason, "not_found")
        self.assertEqual(ctx.exception.kind, "face")

    def test_broken_reference_ambiguous_contiene_feature_id_y_topo_id(self):
        split = self.kernel.boolean(
            "fuse",
            self.kernel.make_box(20.0, 10.0, 20.0),
            self.kernel.make_box(20.0, 10.0, 20.0, origin=(0.0, 10.0, 0.0)),
        )
        self.topo.register(split, FEAT_B)
        with self.assertRaises(BrokenReference) as ctx:
            self.topo.resolve(FEAT_A, self.top_id)
        exc = ctx.exception
        self.assertEqual(exc.reason, "ambiguous")
        self.assertEqual(exc.feature_id, FEAT_A)
        self.assertEqual(exc.topo_id, self.top_id)
        self.assertIn(FEAT_A, str(exc))
        self.assertIn(self.top_id, str(exc))

    def test_broken_reference_es_la_unica_excepcion_de_resolucion(self):
        # Una geometría sin la cara referenciada no puede resolverse por firma:
        # sigue siendo la cara de 400 mm², pero ahora no existe ninguna cara así.
        self.topo.register(self.kernel.make_box(3.0, 3.0, 3.0), FEAT_B)
        try:
            self.topo.resolve(FEAT_A, self.top_id)
        except BrokenReference:
            pass
        except Exception as exc:  # pragma: no cover - documenta la regla
            self.fail("se esperaba BrokenReference, llegó %r" % (exc,))
        else:
            self.fail("resolve debía lanzar BrokenReference")


if __name__ == "__main__":
    unittest.main()
