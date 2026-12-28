# -*- coding: utf-8 -*-
"""Tests del solver de restricciones 2D con Jacobiano analítico (S2).

Criterios S2:
- cada una de las 11 restricciones converge desde geometría perturbada (≥ 0.5 mm
  de error inicial) con norma residual ≤ 1e-9 y la geometría esperada ±1e-9;
- el Jacobiano analítico coincide con diferencias finitas centrales dentro de
  1e-6 relativo para cada restricción;
- rectángulo 40x20 totalmente restringido -> dof == 0; con una distancia menos
  -> dof == 1;
- conjunto inconsistente (distancias 40 y 50 sobre la misma línea) ->
  converged=False con las restricciones en conflicto y sin escribir geometría
  parcial en el documento.
"""

import copy
import math
import unittest

import numpy as np

from hk3d.core.errors import Hk3dError
from hk3d.core.graph import recompute
from hk3d.core.model import Document, Feature
from hk3d.sketch.entities import Arc, Circle, Line, Point, Sketch, default_plane
from hk3d.sketch.feature import sketch_profile
from hk3d.sketch.solver import (
    CONFLICT_TOL,
    CONSTRAINT_TYPES,
    RESIDUAL_TOL,
    SketchSystem,
    solve,
)

DELTA = 1e-9  # tolerancia de geometría esperada (mm)
RECT_CORNERS = [(0.0, 0.0), (40.0, 0.0), (40.0, 20.0), (0.0, 20.0)]


def assert_same_vertices(testcase, profile, corners, delta=DELTA):
    """Compara un contorno con los vértices esperados, sin orden, con tolerancia."""
    testcase.assertEqual(len(profile), len(corners))
    for want in corners:
        nearest = min(
            math.hypot(got[0] - want[0], got[1] - want[1]) for got in profile
        )
        testcase.assertLessEqual(
            nearest, delta, "falta el vértice %r en el contorno %r" % (want, profile)
        )


def _sketch(points, entities, constraints, plane=None):
    return Sketch(
        points=[Point(id=pid, x=x, y=y, fixed=fixed) for (pid, x, y, fixed) in points],
        entities=list(entities),
        constraints=list(constraints),
        plane=plane or default_plane(),
    )


# --------------------------------------------------------------- casos ------


def _case_coincident():
    return {
        "sketch": _sketch(
            [("a", 0.0, 0.0, True), ("b", 0.8, -0.7, False)],
            [],
            [{"id": "c-coin", "type": "coincident", "points": ["a", "b"]}],
        ),
        "constraint": "c-coin",
        "points": {"a": (0.0, 0.0), "b": (0.0, 0.0)},
        "radii": {},
    }


def _case_horizontal():
    return {
        "sketch": _sketch(
            [("a", 0.0, 0.0, True), ("b", 10.6, 0.9, False)],
            [],
            [
                {"id": "c-hor", "type": "horizontal", "points": ["a", "b"]},
                {"id": "c-len", "type": "distance", "points": ["a", "b"], "value": 10.0},
            ],
        ),
        "constraint": "c-hor",
        "points": {"a": (0.0, 0.0), "b": (10.0, 0.0)},
        "radii": {},
    }


def _case_vertical():
    return {
        "sketch": _sketch(
            [("a", 0.0, 0.0, True), ("b", 0.9, 10.6, False)],
            [],
            [
                {"id": "c-ver", "type": "vertical", "points": ["a", "b"]},
                {"id": "c-len", "type": "distance", "points": ["a", "b"], "value": 10.0},
            ],
        ),
        "constraint": "c-ver",
        "points": {"a": (0.0, 0.0), "b": (0.0, 10.0)},
        "radii": {},
    }


def _case_parallel():
    return {
        "sketch": _sketch(
            [
                ("a", 0.0, 0.0, True),
                ("b", 10.0, 0.0, True),
                ("c", 0.0, 5.0, True),
                ("d", 10.0, 5.75, False),
            ],
            [Line(id="L1", p1="a", p2="b"), Line(id="L2", p1="c", p2="d")],
            [
                {"id": "c-par", "type": "parallel", "entities": ["L1", "L2"]},
                {"id": "c-len", "type": "distance", "points": ["c", "d"], "value": 10.0},
            ],
        ),
        "constraint": "c-par",
        "points": {"d": (10.0, 5.0)},
        "radii": {},
    }


def _case_perpendicular():
    return {
        "sketch": _sketch(
            [
                ("a", 0.0, 0.0, True),
                ("b", 10.0, 0.0, True),
                ("c", 0.0, 5.0, True),
                ("d", 1.2, 14.7, False),
            ],
            [Line(id="L1", p1="a", p2="b"), Line(id="L2", p1="c", p2="d")],
            [
                {"id": "c-perp", "type": "perpendicular", "entities": ["L1", "L2"]},
                {"id": "c-len", "type": "distance", "points": ["c", "d"], "value": 10.0},
            ],
        ),
        "constraint": "c-perp",
        "points": {"d": (0.0, 15.0)},
        "radii": {},
    }


def _case_tangent():
    return {
        "sketch": _sketch(
            [("a", 0.0, 0.0, True), ("b", 10.0, 0.0, True), ("c", 5.3, 5.8, False)],
            [Line(id="L1", p1="a", p2="b"), Circle(id="K1", center="c", radius=5.0)],
            [
                {"id": "c-tan", "type": "tangent", "entities": ["L1", "K1"]},
                {"id": "c-rad", "type": "radius", "entity": "K1", "value": 5.0},
                {
                    "id": "c-pos",
                    "type": "distance",
                    "points": ["a", "c"],
                    "value": math.sqrt(50.0),
                },
            ],
        ),
        "constraint": "c-tan",
        "points": {"c": (5.0, 5.0)},
        "radii": {"K1": 5.0},
    }


def _case_distance():
    return {
        "sketch": _sketch(
            [("a", 0.0, 0.0, True), ("b", 39.2, 0.8, False)],
            [],
            [
                {"id": "c-dist", "type": "distance", "points": ["a", "b"], "value": 40.0},
                {"id": "c-hor", "type": "horizontal", "points": ["a", "b"]},
            ],
        ),
        "constraint": "c-dist",
        "points": {"b": (40.0, 0.0)},
        "radii": {},
    }


def _case_angle():
    side = 10.0
    return {
        "sketch": _sketch(
            [
                ("a", 0.0, 0.0, True),
                ("b", 10.0, 0.0, True),
                ("c", 0.0, 0.0, True),
                ("d", 5.7, 8.1, False),
            ],
            [Line(id="L1", p1="a", p2="b"), Line(id="L2", p1="c", p2="d")],
            [
                {
                    "id": "c-ang",
                    "type": "angle",
                    "entities": ["L1", "L2"],
                    "value": 60.0,
                },
                {"id": "c-len", "type": "distance", "points": ["c", "d"], "value": side},
            ],
        ),
        "constraint": "c-ang",
        "points": {
            "d": (
                side * math.cos(math.radians(60.0)),
                side * math.sin(math.radians(60.0)),
            )
        },
        "radii": {},
    }


def _case_radius():
    return {
        "sketch": _sketch(
            [("c", 2.0, 3.0, True)],
            [Circle(id="K1", center="c", radius=4.4)],
            [{"id": "c-rad", "type": "radius", "entity": "K1", "value": 5.0}],
        ),
        "constraint": "c-rad",
        "points": {"c": (2.0, 3.0)},
        "radii": {"K1": 5.0},
    }


def _case_equal_lines():
    return {
        "sketch": _sketch(
            [
                ("a", 0.0, 0.0, True),
                ("b", 10.0, 0.0, True),
                ("c", 0.0, 5.0, True),
                ("d", 10.7, 5.2, False),
            ],
            [Line(id="L1", p1="a", p2="b"), Line(id="L2", p1="c", p2="d")],
            [
                {"id": "c-eq", "type": "equal", "entities": ["L1", "L2"]},
                {"id": "c-hor", "type": "horizontal", "points": ["c", "d"]},
            ],
        ),
        "constraint": "c-eq",
        "points": {"d": (10.0, 5.0)},
        "radii": {},
    }


def _case_equal_circles():
    return {
        "sketch": _sketch(
            [("c1", 0.0, 0.0, True), ("c2", 10.0, 0.0, True)],
            [
                Circle(id="K1", center="c1", radius=4.4),
                Circle(id="K2", center="c2", radius=6.3),
            ],
            [
                {"id": "c-eq", "type": "equal", "entities": ["K1", "K2"]},
                {"id": "c-rad", "type": "radius", "entity": "K1", "value": 5.0},
            ],
        ),
        "constraint": "c-eq",
        "points": {},
        "radii": {"K1": 5.0, "K2": 5.0},
    }


def _case_symmetric():
    return {
        "sketch": _sketch(
            [
                ("u", 0.0, 0.0, True),
                ("v", 0.0, 10.0, True),
                ("a", -5.0, 3.0, True),
                ("b", 4.0, 3.75, False),
            ],
            [Line(id="AX", p1="u", p2="v")],
            [
                {
                    "id": "c-sym",
                    "type": "symmetric",
                    "points": ["a", "b"],
                    "axis": "AX",
                }
            ],
        ),
        "constraint": "c-sym",
        "points": {"a": (-5.0, 3.0), "b": (5.0, 3.0)},
        "radii": {},
    }


CASES = {
    "coincident": _case_coincident,
    "horizontal": _case_horizontal,
    "vertical": _case_vertical,
    "parallel": _case_parallel,
    "perpendicular": _case_perpendicular,
    "tangent": _case_tangent,
    "distance": _case_distance,
    "angle": _case_angle,
    "radius": _case_radius,
    "equal_lines": _case_equal_lines,
    "equal_circles": _case_equal_circles,
    "symmetric": _case_symmetric,
}


def rectangle_sketch(drop=None):
    """Rectángulo 40x20 perturbado: 4 líneas, 4 coincidencias, 2 h, 2 v, 2 distancias."""
    points = [
        ("p0", 0.0, 0.0, True),
        ("p1", 39.4, 0.6, False),
        ("p2", 39.7, 0.9, False),
        ("p3", 40.3, 19.4, False),
        ("p4", 39.8, 19.7, False),
        ("p5", 0.5, 20.6, False),
        ("p6", 0.2, 20.3, False),
        ("p7", -0.4, 0.5, False),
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
    if drop is not None:
        constraints = [c for c in constraints if c["id"] != drop]
    return _sketch(points, entities, constraints)


def rectangle_expected():
    return {
        "p0": (0.0, 0.0),
        "p1": (40.0, 0.0),
        "p2": (40.0, 0.0),
        "p3": (40.0, 20.0),
        "p4": (40.0, 20.0),
        "p5": (0.0, 20.0),
        "p6": (0.0, 20.0),
        "p7": (0.0, 0.0),
    }


# ------------------------------------------------------------- tests -------


class ConstraintListTest(unittest.TestCase):
    def test_the_eleven_constraint_types_are_the_closed_list(self):
        self.assertEqual(
            set(CONSTRAINT_TYPES),
            {
                "coincident",
                "horizontal",
                "vertical",
                "parallel",
                "perpendicular",
                "tangent",
                "distance",
                "angle",
                "radius",
                "equal",
                "symmetric",
            },
        )
        self.assertEqual(len(CONSTRAINT_TYPES), 11)
        self.assertEqual(
            set(CASES),
            {
                "coincident",
                "horizontal",
                "vertical",
                "parallel",
                "perpendicular",
                "tangent",
                "distance",
                "angle",
                "radius",
                "equal_lines",
                "equal_circles",
                "symmetric",
            },
        )

    def test_unknown_constraint_type_raises_hk3d_error(self):
        sketch = _sketch(
            [("a", 0.0, 0.0, True), ("b", 1.0, 0.0, False)],
            [],
            [{"id": "c1", "type": "colineal", "points": ["a", "b"]}],
        )
        with self.assertRaises(Hk3dError) as cm:
            SketchSystem(sketch)
        self.assertIn("colineal", str(cm.exception))


class ConstraintSolutionTest(unittest.TestCase):
    def test_every_constraint_converges_from_perturbed_geometry(self):
        for name in sorted(CASES):
            with self.subTest(constraint=name):
                case = CASES[name]()
                sketch = case["sketch"]
                initial = {p.id: (p.x, p.y) for p in sketch.points}
                radii_initial = {e.id: float(e.radius) for e in sketch.entities if isinstance(e, Circle)}
                # la geometría perturbada se aleja >= 0.5 mm de la esperada
                error = 0.0
                for pid, want in case["points"].items():
                    got = initial[pid]
                    error = max(error, math.hypot(got[0] - want[0], got[1] - want[1]))
                for eid, want in case["radii"].items():
                    error = max(error, abs(radii_initial[eid] - want))
                self.assertGreaterEqual(
                    error, 0.5, "%s: la perturbación inicial debe ser >= 0.5 mm" % name
                )

                result = solve(sketch)

                self.assertTrue(result.converged, "%s: no convergió (%r)" % (name, result))
                self.assertLessEqual(result.residual_norm, RESIDUAL_TOL)
                self.assertEqual(result.conflicts, [])
                self.assertEqual(result.dof, 0)
                for pid, want in case["points"].items():
                    got = result.points[pid]
                    self.assertAlmostEqual(
                        got[0], want[0], delta=DELTA, msg="%s: x de %s" % (name, pid)
                    )
                    self.assertAlmostEqual(
                        got[1], want[1], delta=DELTA, msg="%s: y de %s" % (name, pid)
                    )
                for eid, want in case["radii"].items():
                    self.assertAlmostEqual(
                        result.radii[eid], want, delta=DELTA, msg="%s: radio %s" % (name, eid)
                    )
                # el croquis de entrada no se muta (la geometría resuelta es nueva)
                for p in sketch.points:
                    self.assertEqual((p.x, p.y), initial[p.id])

    def test_analytic_jacobian_matches_central_differences_per_constraint(self):
        step = 1e-6
        for name in sorted(CASES):
            with self.subTest(constraint=name):
                case = CASES[name]()
                system = SketchSystem(case["sketch"])
                constraint = system.constraint(case["constraint"])
                x0 = system.pack()
                residuals = np.asarray(constraint.residuals(x0), dtype=float)
                jacobian = np.asarray(constraint.jacobian(x0), dtype=float)
                self.assertEqual(jacobian.shape, (residuals.size, system.n_vars))
                self.assertGreater(system.n_vars, 0)
                self.assertTrue(np.any(jacobian != 0.0))
                numeric = np.zeros_like(jacobian)
                for col in range(system.n_vars):
                    delta = np.zeros(system.n_vars)
                    delta[col] = step
                    plus = np.asarray(constraint.residuals(x0 + delta), dtype=float)
                    minus = np.asarray(constraint.residuals(x0 - delta), dtype=float)
                    numeric[:, col] = (plus - minus) / (2.0 * step)
                self.assertTrue(
                    np.allclose(jacobian, numeric, rtol=1e-6, atol=1e-7),
                    "%s: jacobiano analítico %r != diferencias finitas %r"
                    % (name, jacobian, numeric),
                )

    def test_system_jacobian_matches_central_differences_on_rectangle(self):
        step = 1e-6
        system = SketchSystem(rectangle_sketch())
        x0 = system.pack()
        jacobian = np.asarray(system.jacobian(x0), dtype=float)
        self.assertEqual(jacobian.shape, (14, system.n_vars))
        numeric = np.zeros_like(jacobian)
        for col in range(system.n_vars):
            delta = np.zeros(system.n_vars)
            delta[col] = step
            numeric[:, col] = (
                system.residuals(x0 + delta) - system.residuals(x0 - delta)
            ) / (2.0 * step)
        self.assertTrue(
            np.allclose(jacobian, numeric, rtol=1e-6, atol=1e-7),
            "jacobiano del sistema != diferencias finitas",
        )

    def test_arc_keeps_start_and_end_on_the_same_radius(self):
        sketch = _sketch(
            [("c", 0.0, 0.0, True), ("s", 5.0, 0.0, True), ("e", 0.3, 5.6, False)],
            [Arc(id="A1", center="c", start="s", end="e")],
            [],
        )
        initial = math.hypot(0.3, 5.6)
        self.assertGreaterEqual(abs(initial - 5.0), 0.5)
        result = solve(sketch)
        self.assertTrue(result.converged)
        self.assertLessEqual(result.residual_norm, RESIDUAL_TOL)
        self.assertAlmostEqual(
            math.hypot(*result.points["e"]), 5.0, delta=DELTA
        )
        self.assertEqual(result.dof, 1)


class DegreesOfFreedomTest(unittest.TestCase):
    def test_rectangle_40x20_is_fully_constrained(self):
        result = solve(rectangle_sketch())
        self.assertTrue(result.converged, "%r" % (result,))
        self.assertLessEqual(result.residual_norm, RESIDUAL_TOL)
        self.assertEqual(result.dof, 0)
        for pid, want in rectangle_expected().items():
            got = result.points[pid]
            self.assertAlmostEqual(got[0], want[0], delta=DELTA, msg="x de %s" % pid)
            self.assertAlmostEqual(got[1], want[1], delta=DELTA, msg="y de %s" % pid)

    def test_rectangle_without_one_distance_has_one_dof(self):
        result = solve(rectangle_sketch(drop="c10"))
        self.assertTrue(result.converged, "%r" % (result,))
        self.assertLessEqual(result.residual_norm, RESIDUAL_TOL)
        self.assertEqual(result.dof, 1)

    def test_sketch_without_constraints_has_all_degrees_of_freedom(self):
        sketch = _sketch(
            [("a", 0.0, 0.0, False), ("b", 1.0, 1.0, False)], [], []
        )
        result = solve(sketch)
        self.assertTrue(result.converged)
        self.assertEqual(result.residual_norm, 0.0)
        self.assertEqual(result.dof, 4)
        self.assertEqual(result.points["a"], (0.0, 0.0))


class InconsistentSketchTest(unittest.TestCase):
    def _inconsistent(self):
        return _sketch(
            [("a", 0.0, 0.0, True), ("b", 44.0, 0.3, False)],
            [],
            [
                {"id": "c40", "type": "distance", "points": ["a", "b"], "value": 40.0},
                {"id": "c50", "type": "distance", "points": ["a", "b"], "value": 50.0},
            ],
        )

    def test_two_conflicting_distances_report_conflicts_and_no_partial_geometry(self):
        sketch = self._inconsistent()
        result = solve(sketch)
        self.assertFalse(result.converged)
        self.assertGreater(result.residual_norm, RESIDUAL_TOL)
        self.assertEqual(sorted(result.conflicts), ["c40", "c50"])
        self.assertGreater(CONFLICT_TOL, 0.0)
        # no devuelve la geometría parcial del intento: quedan los puntos de entrada
        self.assertEqual(result.points["b"], (44.0, 0.3))
        self.assertEqual(result.points["a"], (0.0, 0.0))

    def test_inconsistent_sketch_feature_does_not_write_partial_geometry(self):
        sketch = self._inconsistent()
        doc = Document(name="inconsistente", parameters={})
        doc.add_feature(Feature(type="sketch", id="sk-1", params=sketch.to_dict()))
        before = copy.deepcopy(doc.to_dict())
        report = recompute(doc, object())
        meta = report["sk-1"].meta
        self.assertFalse(meta["converged"])
        self.assertEqual(meta["profile"], [])
        self.assertEqual(meta["points"]["b"], (44.0, 0.3))
        self.assertEqual(doc.to_dict(), before)
        self.assertEqual(sketch_profile(doc, "sk-1"), [])


class SketchFeatureTest(unittest.TestCase):
    def setUp(self):
        self.sketch = rectangle_sketch()
        self.doc = Document(name="rectangulo", parameters={})
        self.feature = Feature(type="sketch", id="sk-1", params=self.sketch.to_dict())
        self.doc.add_feature(self.feature)

    def test_recompute_reports_profile_points_dof_and_convergence(self):
        report = recompute(self.doc, object())
        result = report["sk-1"]
        self.assertEqual(result.type, "sketch")
        self.assertEqual(result.feature_id, "sk-1")
        meta = result.meta
        self.assertTrue(meta["converged"])
        self.assertEqual(meta["dof"], 0)
        self.assertEqual(len(meta["profile"]), 4)
        assert_same_vertices(self, meta["profile"], RECT_CORNERS)
        self.assertEqual(result.shape, meta["profile"])
        for pid, want in rectangle_expected().items():
            got = meta["points"][pid]
            self.assertAlmostEqual(got[0], want[0], delta=DELTA, msg="x de %s" % pid)
            self.assertAlmostEqual(got[1], want[1], delta=DELTA, msg="y de %s" % pid)

    def test_sketch_profile_returns_the_closed_outer_contour_ccw(self):
        profile = sketch_profile(self.doc, "sk-1")
        self.assertIsInstance(profile, list)
        self.assertEqual(len(profile), 4)
        area = 0.0
        for index, (x1, y1) in enumerate(profile):
            x2, y2 = profile[(index + 1) % len(profile)]
            area += x1 * y2 - x2 * y1
        area *= 0.5
        self.assertAlmostEqual(area, 800.0, delta=1e-6)  # 40 x 20, sentido CCW
        corners = RECT_CORNERS
        start = min(
            range(len(profile)),
            key=lambda i: math.hypot(profile[i][0] - corners[0][0], profile[i][1] - corners[0][1]),
        )
        rotated = profile[start:] + profile[:start]
        for got, want in zip(rotated, corners):
            self.assertAlmostEqual(got[0], want[0], delta=DELTA)
            self.assertAlmostEqual(got[1], want[1], delta=DELTA)

    def test_sketch_profile_is_empty_when_the_contour_is_open(self):
        sketch = _sketch(
            [("a", 0.0, 0.0, True), ("b", 10.0, 0.0, False), ("c", 10.0, 10.0, False)],
            [Line(id="L1", p1="a", p2="b"), Line(id="L2", p1="b", p2="c")],
            [{"id": "c1", "type": "distance", "points": ["a", "b"], "value": 10.0}],
        )
        doc = Document(name="abierto", parameters={})
        doc.add_feature(Feature(type="sketch", id="sk-1", params=sketch.to_dict()))
        self.assertEqual(sketch_profile(doc, "sk-1"), [])

    def test_dimension_expressions_come_from_document_parameters(self):
        sketch = rectangle_sketch()
        params = sketch.to_dict()
        for constraint in params["constraints"]:
            if constraint["id"] == "c9":
                constraint["value"] = "w"
            elif constraint["id"] == "c10":
                constraint["value"] = "h"
        params["w"] = "L/2"  # dimensión de primer nivel: el núcleo la evalúa
        params["h"] = "H"
        doc = Document(name="expr", parameters={"L": 80.0, "H": 20.0})
        doc.add_feature(Feature(type="sketch", id="sk-1", params=params))
        report = recompute(doc, object())
        meta = report["sk-1"].meta
        self.assertTrue(meta["converged"])
        self.assertEqual(meta["dof"], 0)
        assert_same_vertices(self, meta["profile"], RECT_CORNERS)
        # sketch_profile evalúa las mismas expresiones sin kernel
        profile = sketch_profile(doc, "sk-1")
        self.assertEqual(len(profile), 4)
        assert_same_vertices(self, profile, RECT_CORNERS)


if __name__ == "__main__":
    unittest.main()
