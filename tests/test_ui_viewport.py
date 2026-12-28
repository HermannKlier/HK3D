# -*- coding: utf-8 -*-
"""Tests de S2 (viewport con picking que devuelve `Ref` con `TopoId`) y S6
(medir, sección y explosión) de `hk3d/ui/viewport.py`.

Headless: el módulo fija `QT_QPA_PLATFORM=offscreen` **antes** de importar
PySide6 y `pyvista.OFF_SCREEN = True` antes de crear cualquier `Plotter`. El
picking es geometría pura (rayo contra la malla teselada + proyección de
aristas/vértices), así que no depende de una ventana ni de una GPU; el render
del widget usa un `Plotter(off_screen=True)` de PyVista.

Depende de: hk3d/ui/viewport.py, hk3d/features/*, hk3d/core/{graph,model,topo_id}.py,
hk3d/kernel/{occ,shapes}.py, PySide6 y pyvista.
"""

import os
import sys
import unittest

# Headless antes de cualquier import de Qt/VTK (ver docstring del módulo).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyvista  # noqa: E402

pyvista.OFF_SCREEN = True

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.model import Document, Feature, geometry_hash  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.features.base import document_topo  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.kernel.shapes import (  # noqa: E402
    edge_endpoints,
    face_area,
    face_centroid,
    face_normal,
    point_distance,
    vertex_point,
)
import hk3d.features  # noqa: E402,F401  (registra croquis y las 9 features)
from hk3d.ui.viewport import SectionResult, Viewport, ViewportWidget  # noqa: E402

#: Arista 20 mm (lado de la caja de los criterios S2/S6).
BOX_SIZE = 20.0
#: Área de una cara de la caja 20³ (mm²).
BOX_FACE_AREA = 400.0


def build_box_document(size=BOX_SIZE):
    """Documento de una caja `size`³ hecha con la feature `extrude`."""
    doc = Document(name="caja %g" % size)
    feature = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja %g mm" % size,
            params={
                "profile": [
                    [0.0, 0.0],
                    [size, 0.0],
                    [size, size],
                    [0.0, size],
                ],
                "depth": size,
            },
        )
    )
    return doc, feature


def build_two_box_document(size=BOX_SIZE, gap=40.0):
    """Documento con dos cuerpos independientes (dos cajas `size`³)."""
    doc = Document(name="dos cajas")
    first = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja izquierda",
            params={
                "profile": [[0.0, 0.0], [size, 0.0], [size, size], [0.0, size]],
                "depth": size,
            },
        )
    )
    offset = size + gap
    second = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja derecha",
            params={
                "profile": [
                    [offset, 0.0],
                    [offset + size, 0.0],
                    [offset + size, size],
                    [offset, size],
                ],
                "depth": size,
            },
        )
    )
    return doc, first, second


def build_beam_document(length=254.0, width=25.4, height=25.4):
    """Viga 254 × 25.4 × 25.4 mm con el largo sobre X (perfil en XY, extrusión en Z).

    El plano x = 127.0 mm corta la viga a mitad de largo y su sección es el
    cuadrado 25.4 × 25.4 = 645.16 mm² del criterio S6.
    """
    doc = Document(
        name="viga 254x25.4x25.4",
        parameters={"L": float(length), "B": float(width), "H": float(height)},
    )
    feature = doc.add_feature(
        Feature(
            type="extrude",
            name="Viga %g mm" % length,
            params={
                "profile": [
                    [0.0, 0.0],
                    [length, 0.0],
                    [length, width],
                    [0.0, width],
                ],
                "depth": height,
            },
        )
    )
    return doc, feature


def _rounded(point, digits=6):
    return tuple(round(float(value), digits) for value in point)


class ViewportFacePickTest(unittest.TestCase):
    """S2 — `pick(x, y)` devuelve `Ref` con `TopoId` resoluble."""

    def setUp(self):
        self.kernel = OccBackend()
        self.doc, self.feature = build_box_document()
        self.viewport = Viewport(self.doc, self.kernel)

    def test_pick_face_returns_ref_with_feature_id_and_topo_id(self):
        x, y = self.viewport.project((10.0, 10.0, 20.0))  # centro de la cara +Z
        ref = self.viewport.pick(x, y)
        self.assertIsInstance(ref, Ref)
        self.assertEqual(ref.kind, "face")
        self.assertEqual(ref.feature_id, self.feature.id)
        self.assertTrue(ref.topo_id)
        self.assertNotIn("anon:", ref.topo_id)
        self.assertNotIn("face-0", ref.topo_id)

    def test_pick_face_resolves_by_topo_id_to_the_known_face(self):
        x, y = self.viewport.project((10.0, 10.0, 20.0))
        ref = self.viewport.pick(x, y)
        resolved = document_topo(self.doc).resolve(ref.feature_id, ref.topo_id)
        self.assertAlmostEqual(face_area(resolved), BOX_FACE_AREA, delta=0.01)
        # es la cara +Z (la que mira a la cámara por defecto, en +X+Y+Z)
        self.assertAlmostEqual(face_centroid(resolved)[2], BOX_SIZE, delta=1e-6)
        self.assertEqual(_rounded(face_normal(resolved)), (0.0, 0.0, 1.0))

    def test_triangle_map_is_keyed_by_geometry_not_by_triangle_order(self):
        triangle_map = self.viewport.triangle_map()
        self.assertEqual(len(triangle_map), 12)  # 6 caras × 2 triángulos
        topo = document_topo(self.doc)
        for key, (feature_id, topo_id) in triangle_map.items():
            self.assertEqual(len(key), 3)
            self.assertEqual(feature_id, self.feature.id)
            resolved = topo.resolve(feature_id, topo_id)
            self.assertAlmostEqual(face_area(resolved), BOX_FACE_AREA, delta=0.01)
        # el mapa no depende del orden de teselación: dos viewports coinciden
        other = Viewport(self.doc, self.kernel)
        self.assertEqual(other.triangle_map(), triangle_map)

    def test_pick_edge_returns_kind_edge_and_the_right_edge(self):
        x, y = self.viewport.project((20.0, 20.0, 10.0))  # arista vertical +X+Y
        ref = self.viewport.pick(x, y, kind="edge")
        self.assertIsInstance(ref, Ref)
        self.assertEqual(ref.kind, "edge")
        self.assertEqual(ref.feature_id, self.feature.id)
        resolved = document_topo(self.doc).resolve(ref.feature_id, ref.topo_id)
        start, end = edge_endpoints(resolved)
        ends = sorted([_rounded(start), _rounded(end)])
        self.assertEqual(ends, [(20.0, 20.0, 0.0), (20.0, 20.0, 20.0)])

    def test_pick_vertex_returns_kind_vertex_and_the_right_vertex(self):
        x, y = self.viewport.project((20.0, 20.0, 20.0))
        ref = self.viewport.pick(x, y, kind="vertex")
        self.assertIsInstance(ref, Ref)
        self.assertEqual(ref.kind, "vertex")
        self.assertEqual(ref.feature_id, self.feature.id)
        resolved = document_topo(self.doc).resolve(ref.feature_id, ref.topo_id)
        self.assertEqual(_rounded(vertex_point(resolved)), (20.0, 20.0, 20.0))

    def test_pick_on_background_returns_none(self):
        self.assertIsNone(self.viewport.pick(1.0, 1.0))
        self.assertIsNone(self.viewport.pick(1.0, 1.0, kind="edge"))
        self.assertIsNone(self.viewport.pick(1.0, 1.0, kind="vertex"))

    def test_pick_with_unknown_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            self.viewport.pick(10.0, 10.0, kind="solid")

    def test_refs_lists_every_face_edge_and_vertex_of_the_document(self):
        faces = self.viewport.refs("face")
        edges = self.viewport.refs("edge")
        vertices = self.viewport.refs("vertex")
        self.assertEqual(len(faces), 6)
        self.assertEqual(len(edges), 12)
        self.assertEqual(len(vertices), 8)
        self.assertTrue(all(ref.kind == "face" for ref in faces))
        self.assertTrue(all(ref.feature_id == self.feature.id for ref in faces))

    def test_empty_document_paints_nothing_and_picks_nothing(self):
        viewport = Viewport(Document(name="vacío"), self.kernel)
        self.assertIsNone(viewport.pick(10.0, 10.0))
        self.assertEqual(viewport.refs("face"), [])
        self.assertEqual(viewport.triangle_map(), {})


class ViewportMeasureTest(unittest.TestCase):
    """S6 — medir distancia y ángulo entre sub-formas."""

    def setUp(self):
        self.kernel = OccBackend()
        self.doc, self.feature = build_box_document()
        self.viewport = Viewport(self.doc, self.kernel)
        self.topo = document_topo(self.doc)
        self.by_normal = {}
        for ref in self.viewport.refs("face"):
            shape = self.topo.resolve(ref.feature_id, ref.topo_id)
            self.by_normal[_rounded(face_normal(shape))] = ref

    def test_distance_between_opposite_faces_is_20mm(self):
        top = self.by_normal[(0.0, 0.0, 1.0)]
        bottom = self.by_normal[(0.0, 0.0, -1.0)]
        distance = self.viewport.measure_distance(top, bottom)
        self.assertAlmostEqual(distance, BOX_SIZE, delta=1e-6)

    def test_distance_between_adjacent_faces_is_20mm(self):
        right = self.by_normal[(1.0, 0.0, 0.0)]
        left = self.by_normal[(-1.0, 0.0, 0.0)]
        self.assertAlmostEqual(
            self.viewport.measure_distance(right, left), BOX_SIZE, delta=1e-6
        )

    def test_angle_between_adjacent_faces_is_90deg(self):
        right = self.by_normal[(1.0, 0.0, 0.0)]
        front = self.by_normal[(0.0, 1.0, 0.0)]
        angle = self.viewport.measure_angle(right, front)
        self.assertAlmostEqual(angle, 90.0, delta=1e-6)

    def test_measure_angle_requires_face_refs(self):
        edge = self.viewport.refs("edge")[0]
        face = self.by_normal[(0.0, 0.0, 1.0)]
        with self.assertRaises(ValueError):
            self.viewport.measure_angle(edge, face)
        with self.assertRaises(ValueError):
            self.viewport.measure_angle(face, edge)


class ViewportSectionTest(unittest.TestCase):
    """S6 — sección con plano sin modificar el documento."""

    def setUp(self):
        self.kernel = OccBackend()
        self.doc, self.feature = build_beam_document()
        self.viewport = Viewport(self.doc, self.kernel)

    def test_section_at_x127_of_the_beam_is_closed_with_area_645_16(self):
        before = self.doc.to_dict()
        before_hash = geometry_hash(self.doc, self.kernel)
        result = self.viewport.section(
            origin=(127.0, 0.0, 0.0), normal=(1.0, 0.0, 0.0)
        )
        self.assertIsInstance(result, SectionResult)
        self.assertTrue(result.closed)
        self.assertEqual(len(result.loops), 1)
        loop = result.loops[0]
        self.assertGreaterEqual(len(loop), 3)
        self.assertLessEqual(point_distance(loop[0], loop[-1]), 1e-6)
        self.assertAlmostEqual(result.area, 645.16, delta=645.16 * 0.005)
        self.assertEqual(self.viewport.section_result, result)
        # la sección es estado de vista: el documento no cambia
        self.assertEqual(self.doc.to_dict(), before)
        self.assertEqual(geometry_hash(self.doc, self.kernel), before_hash)

    def test_section_loop_lies_on_the_plane_and_covers_the_cross_section(self):
        result = self.viewport.section(
            origin=(127.0, 0.0, 0.0), normal=(1.0, 0.0, 0.0)
        )
        loop = result.loops[0]
        for point in loop:
            self.assertAlmostEqual(point[0], 127.0, delta=1e-6)
        # el contorno (polilínea muestreada) barre el cuadrado 25.4 × 25.4
        ys = [point[1] for point in loop]
        zs = [point[2] for point in loop]
        self.assertAlmostEqual(min(ys), 0.0, delta=1e-6)
        self.assertAlmostEqual(max(ys), 25.4, delta=1e-6)
        self.assertAlmostEqual(min(zs), 0.0, delta=1e-6)
        self.assertAlmostEqual(max(zs), 25.4, delta=1e-6)

    def test_section_outside_the_body_has_no_loop_and_zero_area(self):
        result = self.viewport.section(
            origin=(400.0, 0.0, 0.0), normal=(1.0, 0.0, 0.0)
        )
        self.assertEqual(result.loops, [])
        self.assertFalse(result.closed)
        self.assertEqual(result.area, 0.0)

    def test_clear_section_removes_the_view_state(self):
        self.viewport.section(origin=(127.0, 0.0, 0.0), normal=(1.0, 0.0, 0.0))
        self.assertIsNotNone(self.viewport.section_result)
        self.viewport.clear_section()
        self.assertIsNone(self.viewport.section_result)

    def test_section_rejects_a_null_normal(self):
        with self.assertRaises(ValueError):
            self.viewport.section(origin=(0.0, 0.0, 0.0), normal=(0.0, 0.0, 0.0))


class ViewportExplodeTest(unittest.TestCase):
    """S6 — explosión como estado de vista (el documento no cambia)."""

    def setUp(self):
        self.kernel = OccBackend()

    def test_single_body_is_not_displaced(self):
        doc, feature = build_box_document()
        viewport = Viewport(doc, self.kernel)
        before = doc.to_dict()
        offsets = viewport.set_explode(1.0)
        self.assertEqual(offsets, {feature.id: (0.0, 0.0, 0.0)})
        self.assertEqual(viewport.explode_offsets(), offsets)
        self.assertEqual(doc.to_dict(), before)
        # la geometría sigue en su lugar: el picking no cambia
        x, y = viewport.project((10.0, 10.0, 20.0))
        ref = viewport.pick(x, y)
        self.assertIsNotNone(ref)
        self.assertEqual(ref.feature_id, feature.id)

    def test_two_bodies_are_displaced_opposite_and_document_is_untouched(self):
        doc, first, second = build_two_box_document()
        viewport = Viewport(doc, self.kernel)
        before = doc.to_dict()
        before_hash = geometry_hash(doc, self.kernel)
        offsets = viewport.set_explode(1.0)
        self.assertEqual(set(offsets), {first.id, second.id})
        for offset in offsets.values():
            self.assertGreater(max(abs(v) for v in offset), 0.0)
        # se separan sobre el eje que une los dos cuerpos (X) y en sentidos opuestos
        self.assertAlmostEqual(offsets[first.id][0], -offsets[second.id][0], delta=1e-9)
        self.assertLess(offsets[first.id][0], 0.0)
        self.assertGreater(offsets[second.id][0], 0.0)
        self.assertEqual(doc.to_dict(), before)
        self.assertEqual(geometry_hash(doc, self.kernel), before_hash)

    def test_explode_zero_returns_to_the_original_placement(self):
        doc, first, second = build_two_box_document()
        viewport = Viewport(doc, self.kernel)
        viewport.set_explode(1.0)
        offsets = viewport.set_explode(0.0)
        self.assertEqual(offsets, {first.id: (0.0, 0.0, 0.0), second.id: (0.0, 0.0, 0.0)})
        self.assertEqual(viewport.explode_offsets(), offsets)

    def test_negative_explode_factor_is_rejected(self):
        doc, _feature = build_box_document()
        viewport = Viewport(doc, self.kernel)
        with self.assertRaises(ValueError):
            viewport.set_explode(-0.5)


class ViewportWidgetHeadlessTest(unittest.TestCase):
    """S2/S6 — el widget se construye, renderiza y pickea en modo offscreen."""

    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtWidgets

        for widget in QtWidgets.QApplication.topLevelWidgets():
            widget.close()

    def test_widget_renders_offscreen_and_picks_through_the_mouse_slot(self):
        kernel = OccBackend()
        doc, feature = build_box_document()
        widget = ViewportWidget(doc, kernel, width=320, height=240)
        widget.resize(320, 240)
        image = widget.render_image()
        self.assertFalse(image.isNull())
        self.assertEqual(image.width(), 320)
        self.assertEqual(image.height(), 240)

        picked = []
        widget.refPicked.connect(picked.append)
        x, y = widget.viewport.project((10.0, 10.0, 20.0))
        ref = widget.pick_at(x, y)
        self.assertIsInstance(ref, Ref)
        self.assertEqual(ref.kind, "face")
        self.assertEqual(ref.feature_id, feature.id)
        self.assertEqual(picked, [ref])
        widget.close()


if __name__ == "__main__":
    unittest.main()
