# -*- coding: utf-8 -*-
"""Tests del hash geométrico determinista (S5).

El hash dorado se mide con un adaptador de kernel mínimo hecho con build123d/OCP
definido en este mismo archivo (no importa hk3d/kernel/*): caja 254 x 25.4 x 25.4 mm
volumen 163870.6 mm³. El adaptador fija su propia teselación (deflexión lineal
0.1 mm y angular 0.1 rad, una teselación por cara, topo_id "face-<i>" en orden
canónico de caras por centro); el hash dorado depende de esa teselación.
"""

import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Constante dorada medida con _MiniOccKernel sobre la viga 254 x 25.4 x 25.4 mm.
GOLDEN_BOX_HASH = "db61e72a0730abff8cfbb5593defb6f86cd94e60c46a29988a5c1c4f8b7a9702"


class _MiniOccKernel(object):
    """Adaptador de kernel mínimo (build123d/OCP) para medir el hash geométrico."""

    TOL = 0.1
    ANG = 0.1

    def make_box(self, dx, dy, dz):
        from build123d import Box

        return Box(dx, dy, dz)

    def volume(self, shape):
        return float(shape.volume)

    def area(self, shape):
        return float(shape.area)

    def bounding_box(self, shape):
        bb = shape.bounding_box()
        return (
            float(bb.min.X),
            float(bb.min.Y),
            float(bb.min.Z),
            float(bb.max.X),
            float(bb.max.Y),
            float(bb.max.Z),
        )

    def tessellate(self, shape):
        faces = list(shape.faces())

        def key(face):
            c = face.center()
            return (round(float(c.X), 6), round(float(c.Y), 6), round(float(c.Z), 6))

        faces.sort(key=key)
        vertices = []
        triangles = []
        topo_ids = []
        for i, face in enumerate(faces):
            vs, ts = face.tessellate(self.TOL, self.ANG)
            offset = len(vertices)
            for v in vs:
                vertices.append((float(v.X), float(v.Y), float(v.Z)))
            for t in ts:
                triangles.append((offset + int(t[0]), offset + int(t[1]), offset + int(t[2])))
                topo_ids.append("face-%d" % i)
        return SimpleNamespace(vertices=vertices, triangles=triangles, triangle_topo_ids=topo_ids)


class _BoxImpl(object):
    type = "box"

    def apply(self, ctx):
        from hk3d.core.model import Result

        p = ctx.params
        shape = ctx.kernel.make_box(p["L"], p["H"], p["H"])
        return Result(shape=shape, feature_id=ctx.feature.id, type=self.type)


def build_box_doc(length=254.0, height=25.4, unused=None, doc_id=None, feature_id=None):
    from hk3d.core.model import Document, Feature

    params = {"L": length, "H": height}
    if unused is not None:
        params["no_usado"] = unused
    doc = Document(
        name="viga dorada",
        parameters=params,
        id=doc_id or "00000000-0000-4000-8000-000000000001",
    )
    doc.add_feature(
        Feature(
            type="box",
            name="Caja base",
            id=feature_id or "00000000-0000-4000-8000-0000000000aa",
            params={"L": "L", "H": "H"},
        )
    )
    return doc


def hash_box_doc(**kwargs):
    from hk3d.core.model import geometry_hash

    return geometry_hash(build_box_doc(**kwargs), _MiniOccKernel(), impls={"box": _BoxImpl()})


class GeometryHashTest(unittest.TestCase):
    def test_golden_hash_of_beam_254x25_4x25_4(self):
        from hk3d.core.model import geometry_hash

        kernel = _MiniOccKernel()
        doc = build_box_doc()
        report_kernel_volume = None
        h = geometry_hash(doc, kernel, impls={"box": _BoxImpl()})
        self.assertEqual(GOLDEN_BOX_HASH, h)
        shape = kernel.make_box(254.0, 25.4, 25.4)
        report_kernel_volume = kernel.volume(shape)
        self.assertAlmostEqual(report_kernel_volume, 163870.6, delta=0.1)

    def test_hash_is_stable_across_recomputes(self):
        from hk3d.core.graph import recompute
        from hk3d.core.model import geometry_hash

        kernel = _MiniOccKernel()
        impls = {"box": _BoxImpl()}
        doc = build_box_doc()
        recompute(doc, kernel, impls=impls)
        h1 = geometry_hash(doc, kernel, impls=impls)
        recompute(doc, kernel, impls=impls)
        h2 = geometry_hash(doc, kernel, impls=impls)
        self.assertEqual(h1, h2)
        self.assertEqual(h1, hash_box_doc())
        self.assertEqual(len(h1), 64)
        int(h1, 16)

    def test_hash_changes_when_geometry_changes(self):
        self.assertNotEqual(hash_box_doc(length=254.0), hash_box_doc(length=260.0))

    def test_hash_unchanged_by_unused_parameter(self):
        self.assertEqual(hash_box_doc(), hash_box_doc(unused=99.0))

    def test_hash_is_geometry_only_independent_of_ids_and_names(self):
        self.assertEqual(
            hash_box_doc(),
            hash_box_doc(
                doc_id="11111111-1111-4111-8111-111111111111",
                feature_id="22222222-2222-4222-8222-222222222222",
            ),
        )

    def test_hash_is_identical_in_a_fresh_python_process(self):
        code = (
            "import tests.test_core_hash as t\n"
            "print(t.hash_box_doc())\n"
        )
        out = subprocess.run(
            [sys.executable, "-c", code],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=300,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), hash_box_doc())


# Constante dorada medida con el kernel OCCT real (hk3d/kernel/occ.py), que es el
# que usa producción: viga 254 x 25.4 x 25.4 mm vía OccBackend y un impl "box".
GOLDEN_BOX_HASH_OCC = "2c426078d34faa46daee8a7b9b727a0fbf622e5f2fd232f04d514e0ff86b391c"


class RealKernelHashTest(unittest.TestCase):
    """S5 — hash dorado con el backend OCCT real (no el adaptador del test)."""

    def test_golden_hash_of_beam_with_occ_backend(self):
        from hk3d.core.model import Document, Feature, Result, geometry_hash
        from hk3d.kernel.occ import OccBackend

        kernel = OccBackend()

        class _BoxImpl(object):
            type = "box"

            def apply(self, ctx):
                p = ctx.params
                return Result(
                    shape=kernel.make_box(p["L"], p["W"], p["H"]),
                    feature_id=ctx.feature.id,
                    type="box",
                )

        doc = Document(name="viga", parameters={"L": 254.0, "W": 25.4, "H": 25.4})
        doc.add_feature(
            Feature(type="box", params={"L": "L", "W": "W", "H": "H"}, id="f-box")
        )
        h = geometry_hash(doc, kernel, impls={"box": _BoxImpl()})
        self.assertEqual(h, GOLDEN_BOX_HASH_OCC)


if __name__ == "__main__":
    unittest.main()
