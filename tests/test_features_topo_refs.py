# -*- coding: utf-8 -*-
"""Tests de referencias por `TopoId` entre features (M3: S4).

Criterios:
- un `fillet` sobre una arista seleccionada por `Ref` sobrevive al cambio de un
  parámetro aguas arriba que altera la altura de la caja: el radio rige sobre la
  arista homóloga y el volumen esperado queda dentro de ±0.01 mm³ (se verifica
  además que la cara de redondeo quede en la arista homóloga y no en otra);
- si la arista desaparece, `recompute` lanza `BrokenReference` y no se aplica el
  fillet en otra arista (el kernel no llega a invocar `fillet`);
- cada feature aplicada registra sus sub-formas en el `TopoId` del documento:
  una feature aguas abajo puede referenciar una cara del resultado del fillet.

La caja se modela con el croquis restringido (S1/S2) + `extrude`, de modo que el
cambio de altura es un cambio de parámetro del documento.

Depende de: hk3d/features/*, hk3d/sketch/*, hk3d/core/{errors,graph,model,topo_id}.py,
hk3d/kernel/{occ,shapes}.py.
"""

import math
import unittest

import hk3d.features  # noqa: F401  (registra las features y el croquis)
from hk3d.core.errors import BrokenReference
from hk3d.core.graph import recompute
from hk3d.core.model import Document, Feature
from hk3d.core.topo_id import Ref
from hk3d.features.base import document_topo
from hk3d.kernel import shapes as shp
from hk3d.kernel.occ import OccBackend
from hk3d.sketch.entities import Line, Point, Sketch

TOL = 0.01
#: Área que deja de existir por mm de arista al redondear con radio 2 (mm²).
FILLET_SECTION = 4.0 - math.pi


class _RecordingKernel(object):
    """Proxy del kernel OCCT que anota las operaciones invocadas."""

    def __init__(self):
        self._real = OccBackend()
        self.calls = []

    def __getattr__(self, name):
        attr = getattr(self._real, name)
        if not callable(attr):
            return attr

        def wrapper(*args, **kwargs):
            self.calls.append(name)
            return attr(*args, **kwargs)

        return wrapper


def square_sketch_params(width, height):
    """Croquis de rectángulo (0,0)-(width,height) con las 10 restricciones de S1.

    Parte de una geometría perturbada (el solver la corrige) y expresa las dos
    distancias como dimensiones de primer nivel `W` y `Hh` de la feature.
    """
    points = [
        Point(id="p0", x=0.0, y=0.0, fixed=True),
        Point(id="p1", x=width + 0.4, y=0.5),
        Point(id="p2", x=width + 0.6, y=-0.4),
        Point(id="p3", x=width + 0.3, y=height + 0.4),
        Point(id="p4", x=width - 0.4, y=height + 0.5),
        Point(id="p5", x=-0.3, y=height + 0.6),
        Point(id="p6", x=0.4, y=height - 0.5),
        Point(id="p7", x=-0.5, y=0.3),
    ]
    entities = [
        Line(id="L1", p1="p0", p2="p1"),
        Line(id="L2", p1="p2", p2="p3"),
        Line(id="L3", p1="p4", p2="p5"),
        Line(id="L4", p1="p6", p2="p7"),
    ]
    constraints = [
        {"id": "c1", "type": "coincident", "points": ["p1", "p2"]},
        {"id": "c2", "type": "coincident", "points": ["p3", "p4"]},
        {"id": "c3", "type": "coincident", "points": ["p5", "p6"]},
        {"id": "c4", "type": "coincident", "points": ["p7", "p0"]},
        {"id": "c5", "type": "horizontal", "points": ["p0", "p1"]},
        {"id": "c6", "type": "horizontal", "points": ["p4", "p5"]},
        {"id": "c7", "type": "vertical", "points": ["p2", "p3"]},
        {"id": "c8", "type": "vertical", "points": ["p6", "p7"]},
        {"id": "c9", "type": "distance", "points": ["p0", "p1"], "value": "W"},
        {"id": "c10", "type": "distance", "points": ["p2", "p3"], "value": "Hh"},
    ]
    sketch = Sketch(points=points, entities=entities, constraints=constraints)
    return dict(sketch.to_dict(), W="W", Hh="Hh")


def triangle_sketch_params():
    """Croquis de triángulo rectángulo (0,0)-(20,0)-(0,20), totalmente restringido."""
    points = [
        Point(id="p0", x=0.0, y=0.0, fixed=True),
        Point(id="p1", x=20.0, y=0.0),
        Point(id="p2", x=0.0, y=20.0),
    ]
    entities = [
        Line(id="L1", p1="p0", p2="p1"),
        Line(id="L2", p1="p1", p2="p2"),
        Line(id="L3", p1="p2", p2="p0"),
    ]
    constraints = [
        {"id": "c1", "type": "horizontal", "points": ["p0", "p1"]},
        {"id": "c2", "type": "vertical", "points": ["p0", "p2"]},
        {"id": "c3", "type": "distance", "points": ["p0", "p1"], "value": 20.0},
        {"id": "c4", "type": "distance", "points": ["p0", "p2"], "value": 20.0},
    ]
    sketch = Sketch(points=points, entities=entities, constraints=constraints)
    return dict(sketch.to_dict())


def replace_sketch_with_triangle(doc, sketch_feature):
    """Cambio aguas arriba: el croquis pasa de cuadrado a triángulo."""
    sketch_feature.params = triangle_sketch_params()


def restore_square_sketch(doc, sketch_feature):
    """Restaura el croquis cuadrado original de `doc`."""
    sketch_feature.params = square_sketch_params(
        doc.parameters["W"], doc.parameters["Hh"]
    )


def build_box_doc(width, height, depth):
    """Documento box `W x Hh x D` (croquis restringido + `extrude`) y su feature."""
    doc = Document(
        name="caja croquis",
        parameters={"W": float(width), "Hh": float(height), "D": float(depth)},
    )
    sketch = doc.add_feature(
        Feature(type="sketch", name="Croquis", params=square_sketch_params(width, height))
    )
    box = doc.add_feature(
        Feature(
            type="extrude",
            name="Extrude",
            params={"depth": "D"},
            inputs=[Ref(sketch.id, "profile", "face")],
        )
    )
    return doc, box


def sketch_of(doc):
    """Primera feature de tipo croquis del documento."""
    for feature in doc.features.values():
        if feature.type == "sketch":
            return feature
    raise AssertionError("el documento no tiene ninguna feature de croquis")


def pick_topo_id(doc, shape, kind, predicate):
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


def bottom_front_x_edge(edge):
    """Arista inferior delantera (la del eje X en y=0, z=0)."""
    centroid = shp.edge_centroid(edge)
    return abs(centroid[1]) < 1e-6 and abs(centroid[2]) < 1e-6


def vertical_edge_at_origin(edge):
    """Arista vertical en (x, y) = (0, 0)."""
    centroid = shp.edge_centroid(edge)
    return abs(centroid[0]) < 1e-6 and abs(centroid[1]) < 1e-6


def cylinder_face_centroids(shape):
    """Centroides de las caras no planas (las caras de redondeo)."""
    return [
        shp.face_centroid(face)
        for face in shp.unique_subshapes(shape, "face")
        if shp.surface_form(face) != "plane"
    ]


class FilletRefSurvivalTest(unittest.TestCase):
    """S4 — el `fillet` por `Ref` sobrevive al cambio de altura aguas arriba."""

    def setUp(self):
        self.kernel = _RecordingKernel()
        # Caja 30 x 20 x 20; la arista referenciada es la inferior delantera
        # (largo 30): no cambia al cambiar la altura `D`.
        self.doc, self.box = build_box_doc(30.0, 20.0, 20.0)
        report = recompute(self.doc, self.kernel)
        box_shape = report[self.box.id].shape
        self.edge_id = pick_topo_id(self.doc, box_shape, "edge", bottom_front_x_edge)
        self.fillet = self.doc.add_feature(
            Feature(
                type="fillet",
                name="Fillet",
                params={"radius": 2.0},
                inputs=[Ref(self.box.id, self.edge_id, "edge")],
            )
        )
        self.report = recompute(self.doc, self.kernel)

    def test_fillet_by_ref_applies_to_the_referenced_edge(self):
        volume = self.kernel.volume(self.report[self.fillet.id].shape)
        self.assertAlmostEqual(volume, 30.0 * 20.0 * 20.0 - 30.0 * FILLET_SECTION, delta=TOL)
        centroids = cylinder_face_centroids(self.report[self.fillet.id].shape)
        self.assertEqual(len(centroids), 1)
        self.assertAlmostEqual(centroids[0][0], 15.0, delta=1e-6)
        self.assertLess(centroids[0][1], 1.5)
        self.assertLess(centroids[0][2], 1.5)

    def test_fillet_by_ref_survives_height_change_on_the_homologous_edge(self):
        self.doc.parameters["D"] = 25.0
        self.kernel.calls.clear()
        report = recompute(self.doc, self.kernel)
        self.assertIn("fillet", self.kernel.calls)
        volume = self.kernel.volume(report[self.fillet.id].shape)
        self.assertAlmostEqual(volume, 30.0 * 20.0 * 25.0 - 30.0 * FILLET_SECTION, delta=TOL)
        centroids = cylinder_face_centroids(report[self.fillet.id].shape)
        self.assertEqual(len(centroids), 1)
        # La cara de redondeo sigue en la arista homóloga (y≈0.73, z≈0.73), no
        # en la arista superior (z≈24.27) ni en otra arista de la caja.
        self.assertAlmostEqual(centroids[0][0], 15.0, delta=1e-6)
        self.assertLess(centroids[0][1], 1.5)
        self.assertLess(centroids[0][2], 1.5)
        # El resultado sigue siendo un cuerpo válido de una sola pieza.
        self.assertIs(self.kernel.validate(report[self.fillet.id].shape), True)

    def test_downstream_ref_resolves_against_the_fillet_result_shape(self):
        shape = self.report[self.fillet.id].shape
        top_id = pick_topo_id(
            self.doc, shape, "face", lambda f: abs(shp.face_centroid(f)[2] - 20.0) < 1e-6
        )
        # Sin `center`/`axis`: el agujero se ubica con el centroide y la normal
        # de la cara referenciada (el eje sale hacia afuera del sólido).
        hole = self.doc.add_feature(
            Feature(
                type="hole",
                name="Hole",
                params={"diameter": 10.0, "through": True},
                inputs=[Ref(self.fillet.id, top_id, "face")],
            )
        )
        report = recompute(self.doc, self.kernel)
        expected = (
            30.0 * 20.0 * 20.0
            - 30.0 * FILLET_SECTION
            - math.pi * 5.0 ** 2 * 20.0
        )
        self.assertAlmostEqual(self.kernel.volume(report[hole.id].shape), expected, delta=TOL)


class FilletRefDisappearedTest(unittest.TestCase):
    """S4 — si la arista referenciada desaparece: `BrokenReference`, nada se aplica."""

    def setUp(self):
        self.kernel = _RecordingKernel()
        self.doc, self.box = build_box_doc(20.0, 20.0, 20.0)
        self.sketch = sketch_of(self.doc)
        report = recompute(self.doc, self.kernel)
        box_shape = report[self.box.id].shape
        # Última arista del cubo 20³: la vertical en (20, 20).
        topo = document_topo(self.doc)
        ids = topo.ids_of(box_shape, "edge")
        subs = shp.unique_subshapes(box_shape, "edge")
        self.edge_id = pick_topo_id(
            self.doc,
            box_shape,
            "edge",
            lambda e: abs(shp.edge_centroid(e)[0] - 20.0) < 1e-6
            and abs(shp.edge_centroid(e)[1] - 20.0) < 1e-6,
        )
        self.assertEqual(self.edge_id, ids[-1], "la arista referenciada es la última del cubo")
        self.assertEqual(len(subs), 12)
        self.fillet = self.doc.add_feature(
            Feature(
                type="fillet",
                name="Fillet",
                params={"radius": 2.0},
                inputs=[Ref(self.box.id, self.edge_id, "edge")],
            )
        )
        self.report = recompute(self.doc, self.kernel)

    def test_reference_is_valid_before_the_change(self):
        volume = self.kernel.volume(self.report[self.fillet.id].shape)
        self.assertAlmostEqual(volume, 8000.0 - 20.0 * FILLET_SECTION, delta=TOL)

    def test_missing_edge_raises_broken_reference_and_never_fillets_another_edge(self):
        # El croquis aguas arriba pasa de cuadrado 20x20 a un triángulo rectángulo
        # (0,0)-(20,0)-(0,20): el prisma resultante tiene 9 aristas (la arista
        # referenciada, la última del cubo, ya no existe) y dos aristas de largo
        # 20 empatan como candidatas.
        replace_sketch_with_triangle(self.doc, self.sketch)
        self.kernel.calls.clear()
        with self.assertRaises(BrokenReference) as cm:
            recompute(self.doc, self.kernel)
        exc = cm.exception
        self.assertEqual(exc.feature_id, self.box.id)
        self.assertEqual(exc.topo_id, self.edge_id)
        self.assertEqual(exc.kind, "edge")
        self.assertEqual(exc.reason, "ambiguous")
        # El kernel nunca llegó a redondear: el fillet no se aplicó en otra arista.
        self.assertNotIn("fillet", self.kernel.calls)

    def test_broken_reference_from_topoid_is_not_silenced_with_raise_broken_false(self):
        replace_sketch_with_triangle(self.doc, self.sketch)
        self.kernel.calls.clear()
        with self.assertRaises(BrokenReference):
            recompute(self.doc, self.kernel, raise_broken=False)
        self.assertNotIn("fillet", self.kernel.calls)

    def test_failure_leaves_no_partial_result(self):
        replace_sketch_with_triangle(self.doc, self.sketch)
        with self.assertRaises(BrokenReference):
            recompute(self.doc, self.kernel)
        # Al volver al croquis cuadrado el resultado válido anterior sigue en pie:
        # no quedó ninguna geometría parcial del intento fallido.
        restore_square_sketch(self.doc, self.sketch)
        report = recompute(self.doc, self.kernel)
        shape = report[self.fillet.id].shape
        self.assertAlmostEqual(
            self.kernel.volume(shape), 8000.0 - 20.0 * FILLET_SECTION, delta=TOL
        )
        self.assertIs(self.kernel.validate(shape), True)


class ShellRefDisappearedTest(unittest.TestCase):
    """S4 — si la cara referenciada desaparece: `BrokenReference` (not_found)."""

    def setUp(self):
        self.kernel = _RecordingKernel()
        self.doc, self.box = build_box_doc(20.0, 20.0, 20.0)
        self.sketch = sketch_of(self.doc)
        report = recompute(self.doc, self.kernel)
        box_shape = report[self.box.id].shape
        topo = document_topo(self.doc)
        face_ids = topo.ids_of(box_shape, "face")
        # Cara lateral +X del cubo: la última cara registrada (índice 5).
        self.top_id = pick_topo_id(
            self.doc,
            box_shape,
            "face",
            lambda f: abs(shp.face_centroid(f)[0] - 20.0) < 1e-6,
        )
        self.assertEqual(self.top_id, face_ids[-1], "la cara referenciada es la última del cubo")
        self.assertEqual(len(face_ids), 6)
        self.shell = self.doc.add_feature(
            Feature(
                type="shell",
                name="Shell",
                params={"thickness": 2.0},
                inputs=[Ref(self.box.id, self.top_id, "face")],
            )
        )
        self.report = recompute(self.doc, self.kernel)

    def test_shell_with_open_side_face_before_the_change(self):
        # Cubo 20³ vaciado con espesor 2 y la cara lateral +X abierta: 3392 mm³.
        self.assertAlmostEqual(
            self.kernel.volume(self.report[self.shell.id].shape), 3392.0, delta=TOL
        )

    def test_missing_face_raises_broken_reference_without_applying_the_shell(self):
        replace_sketch_with_triangle(self.doc, self.sketch)
        self.kernel.calls.clear()
        with self.assertRaises(BrokenReference) as cm:
            recompute(self.doc, self.kernel)
        exc = cm.exception
        self.assertEqual(exc.feature_id, self.box.id)
        self.assertEqual(exc.topo_id, self.top_id)
        self.assertEqual(exc.kind, "face")
        self.assertEqual(exc.reason, "not_found")
        self.assertNotIn("shell", self.kernel.calls)


if __name__ == "__main__":
    unittest.main()
