# -*- coding: utf-8 -*-
"""Tests de las entidades 2D serializables del croquis (S1).

Criterio S1: un croquis con 4 líneas + 4 coincidencias + 2 horizontales +
2 verticales + 2 distancias hace round-trip `save`/`load` con `to_dict()`
idéntico; las entidades referencian puntos por id (no por índice);
`hk3d/core/graph.py::topo_order` incluye el croquis antes de la feature que lo
consume.
"""

import tempfile
import unittest

from hk3d.core.errors import Hk3dError
from hk3d.core.graph import topo_order
from hk3d.core.model import Document, Feature
from hk3d.core.serialize import load, save
from hk3d.core.topo_id import Ref
from hk3d.sketch.entities import (
    Arc,
    Circle,
    Line,
    Point,
    Sketch,
    Spline,
    default_plane,
    entity_from_dict,
)


def rectangle_sketch():
    """Croquis del criterio S1 (rectángulo 40x20 perturbado, puntos por id)."""
    points = [
        Point(id="p0", x=0.0, y=0.0, fixed=True),
        Point(id="p1", x=39.4, y=0.6),
        Point(id="p2", x=39.7, y=0.9),
        Point(id="p3", x=40.3, y=19.4),
        Point(id="p4", x=39.8, y=19.7),
        Point(id="p5", x=0.5, y=20.6),
        Point(id="p6", x=0.2, y=20.3),
        Point(id="p7", x=-0.4, y=0.5),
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
        {"id": "c9", "type": "distance", "points": ["p0", "p1"], "value": 40.0},
        {"id": "c10", "type": "distance", "points": ["p2", "p3"], "value": 20.0},
    ]
    return Sketch(
        points=points, entities=entities, constraints=constraints, plane=default_plane()
    )


class EntitySerializationTest(unittest.TestCase):
    def test_all_entity_kinds_roundtrip_through_to_dict_from_dict(self):
        entities = [
            Point(id="p0", x=1.5, y=-2.25, fixed=True),
            Line(id="L1", p1="p0", p2="p1"),
            Circle(id="K1", center="p0", radius=5.5),
            Arc(id="A1", center="p0", start="p1", end="p2"),
            Spline(id="S1", points=["p0", "p1", "p2"], closed=False),
        ]
        for entity in entities:
            with self.subTest(entity=type(entity).__name__):
                data = entity.to_dict()
                restored = entity_from_dict(data)
                self.assertIsInstance(restored, type(entity))
                self.assertEqual(restored.to_dict(), data)
                self.assertEqual(restored, entity)

    def test_line_circle_arc_and_spline_reference_points_by_id(self):
        line = Line(id="L1", p1="p0", p2="p1")
        circle = Circle(id="K1", center="p0", radius=3.0)
        arc = Arc(id="A1", center="p0", start="p1", end="p2")
        spline = Spline(id="S1", points=["p0", "p1", "p2", "p3"])
        for entity, expected in (
            (line, ["p0", "p1"]),
            (circle, ["p0"]),
            (arc, ["p0", "p1", "p2"]),
            (spline, ["p0", "p1", "p2", "p3"]),
        ):
            with self.subTest(entity=entity.id):
                self.assertEqual(entity.point_ids(), expected)
                for pid in expected:
                    self.assertIsInstance(pid, str)

    def test_entity_reference_is_independent_of_the_points_list_order(self):
        sketch = rectangle_sketch()
        reference = sketch.entities[0].to_dict()
        self.assertEqual(reference, {"kind": "line", "id": "L1", "p1": "p0", "p2": "p1"})
        sketch.points.reverse()
        self.assertEqual(sketch.entities[0].to_dict(), reference)
        self.assertTrue(sketch.validate())

    def test_unknown_entity_kind_raises_hk3d_error(self):
        with self.assertRaises(Hk3dError) as cm:
            entity_from_dict({"kind": "elipse", "id": "e1"})
        self.assertIn("elipse", str(cm.exception))


class SketchValidationTest(unittest.TestCase):
    def test_rectangle_sketch_is_valid(self):
        sketch = rectangle_sketch()
        self.assertTrue(sketch.validate())
        self.assertEqual(len(sketch.points), 8)
        self.assertEqual(len(sketch.entities), 4)
        self.assertEqual(len(sketch.constraints), 10)

    def test_entity_referencing_a_missing_point_raises_hk3d_error(self):
        sketch = rectangle_sketch()
        sketch.entities.append(Line(id="L9", p1="p0", p2="fantasma"))
        with self.assertRaises(Hk3dError) as cm:
            sketch.validate()
        self.assertIn("fantasma", str(cm.exception))

    def test_constraint_referencing_a_missing_point_raises_hk3d_error(self):
        sketch = rectangle_sketch()
        sketch.constraints.append(
            {"id": "c99", "type": "distance", "points": ["p0", "pX"], "value": 10.0}
        )
        with self.assertRaises(Hk3dError) as cm:
            sketch.validate()
        self.assertIn("pX", str(cm.exception))

    def test_duplicate_ids_raise_hk3d_error(self):
        sketch = Sketch(
            points=[Point(id="p0", x=0.0, y=0.0), Point(id="p0", x=1.0, y=1.0)]
        )
        with self.assertRaises(Hk3dError) as cm:
            sketch.validate()
        self.assertIn("p0", str(cm.exception))

    def test_plane_must_be_a_dict(self):
        # El núcleo evalúa como expresión numérica todo string de PRIMER NIVEL de
        # Feature.params (hk3d/core/graph.py::_evaluate_feature_params): el plano
        # no puede ser un string de primer nivel.
        with self.assertRaises(Hk3dError) as cm:
            Sketch.from_dict({"plane": "XY", "points": [], "entities": [], "constraints": []})
        self.assertIn("plano", str(cm.exception))

    def test_plane_with_null_normal_raises_hk3d_error(self):
        with self.assertRaises(Hk3dError) as cm:
            Sketch.from_dict(
                {"plane": {"origin": [0, 0, 0], "normal": [0, 0, 0], "x_axis": [1, 0, 0]}}
            )
        self.assertIn("normal", str(cm.exception))


class SketchRoundTripTest(unittest.TestCase):
    def test_sketch_to_dict_has_plane_points_entities_and_constraints(self):
        data = rectangle_sketch().to_dict()
        self.assertEqual(
            sorted(data), ["constraints", "entities", "plane", "points"]
        )
        self.assertEqual(len(data["points"]), 8)
        self.assertEqual(len(data["entities"]), 4)
        self.assertEqual(len(data["constraints"]), 10)
        self.assertEqual(data["plane"]["normal"], [0.0, 0.0, 1.0])

    def test_sketch_feature_save_load_roundtrip_keeps_to_dict_identical(self):
        sketch = rectangle_sketch()
        doc = Document(name="croquis", parameters={"L": 40.0, "H": 20.0})
        feature = Feature(
            type="sketch", name="Croquis rectángulo", params=sketch.to_dict(), id="sk-1"
        )
        doc.add_feature(feature)
        before = doc.to_dict()

        with tempfile.TemporaryDirectory() as tmp:
            path = "%s/croquis.hk3d.json" % tmp
            save(doc, path)
            loaded = load(path)

        self.assertEqual(loaded.to_dict(), before)
        loaded_feature = loaded.features["sk-1"]
        self.assertEqual(loaded_feature.type, "sketch")
        self.assertEqual(loaded_feature.params, feature.params)
        self.assertEqual(Sketch.from_dict(loaded_feature.params).to_dict(), sketch.to_dict())
        self.assertEqual(loaded_feature.params["constraints"], sketch.to_dict()["constraints"])

    def test_extra_top_level_dimension_params_do_not_break_from_dict(self):
        # Las dimensiones viajan como parámetros de primer nivel (el núcleo las
        # evalúa y las incluye en la firma de recompute); from_dict las ignora.
        sketch = rectangle_sketch()
        params = sketch.to_dict()
        params["w"] = "L"
        params["h"] = "H"
        restored = Sketch.from_dict(params)
        self.assertEqual(restored.to_dict(), sketch.to_dict())


class SketchTopoOrderTest(unittest.TestCase):
    def setUp(self):
        self.sketch = rectangle_sketch()

    def _doc(self, sketch_first):
        doc = Document(name="con croquis", parameters={"depth": 25.4})
        sketch_feature = Feature(
            type="sketch", id="sk-1", params=self.sketch.to_dict()
        )
        extrude = Feature(
            type="extrude",
            id="ex-1",
            params={"depth": "depth"},
            inputs=[Ref(feature_id="sk-1", topo_id="profile", kind="face")],
        )
        if sketch_first:
            doc.add_feature(sketch_feature)
            doc.add_feature(extrude)
        else:
            doc.add_feature(extrude)
            doc.add_feature(sketch_feature)
        return doc

    def test_topo_order_places_the_sketch_before_the_consuming_feature(self):
        for sketch_first in (True, False):
            with self.subTest(sketch_first=sketch_first):
                order = topo_order(self._doc(sketch_first))
                self.assertEqual(order, ["sk-1", "ex-1"])
                self.assertLess(order.index("sk-1"), order.index("ex-1"))


if __name__ == "__main__":
    unittest.main()
