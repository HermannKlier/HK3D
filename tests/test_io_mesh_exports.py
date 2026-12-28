# -*- coding: utf-8 -*-
"""Tests de export de malla STL binario y 3MF (M6: S1).

Criterios observables:
- el STL binario de la viga 254×25.4×25.4 mm (163870.6 mm³) es cerrado: cada
  arista soldada por posición pertenece a exactamente 2 triángulos, con 0
  aristas libres y orientación consistente;
- su volumen por divergencia coincide con el volumen BRep dentro de 1 %;
- el 3MF es un ZIP legible con las tres entradas obligatorias
  (`[Content_Types].xml`, `_rels/.rels`, `3D/3dmodel.model`), declara unidad
  milímetro y su volumen de malla coincide dentro de 1 %;
- ambos archivos se escriben en el directorio temporal del test.

Depende de: examples/viga_parametrica.py, hk3d/kernel/occ.py, hk3d/io/stl.py,
hk3d/io/threemf.py.
"""

import os
import struct
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples import viga_parametrica as viga  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.io import stl as stl_io  # noqa: E402
from hk3d.io import threemf as threemf_io  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402

#: Volumen de la viga 254 × 25.4 × 25.4 mm (mm³).
VIGA_VOLUME = 254.0 * 25.4 * 25.4
#: Tolerancia relativa de volumen de malla del criterio S1.
VOLUME_REL_TOL = 0.01
#: Entradas obligatorias del contenedor 3MF.
THREEMF_ENTRIES = ("[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model")
#: Namespace de core spec 3MF (para localizar `model`/`mesh`/`vertex`).
NS_3MF = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


# ------------------------------------------------------------- helpers ------


def build_viga_shape():
    """Recomputa el documento viga de M3 y devuelve `(kernel, shape)`."""
    kernel = OccBackend()
    doc, _sketch, extrude = viga.build_viga_document()
    report = recompute(doc, kernel)
    return kernel, report[extrude.id].shape


def parse_binary_stl(path):
    """Lee un STL binario y devuelve la lista de triángulos ((x,y,z) × 3)."""
    with open(path, "rb") as handle:
        data = handle.read()
    if len(data) < 84:
        raise AssertionError("STL demasiado corto: %d bytes" % (len(data),))
    count = struct.unpack("<I", data[80:84])[0]
    expected = 84 + 50 * count
    if len(data) != expected:
        raise AssertionError(
            "tamaño STL inconsistente: %d bytes para %d triángulos (esperado %d)"
            % (len(data), count, expected)
        )
    triangles = []
    offset = 84
    for _index in range(count):
        values = struct.unpack("<12fH", data[offset:offset + 50])
        triangles.append(
            (
                (values[3], values[4], values[5]),
                (values[6], values[7], values[8]),
                (values[9], values[10], values[11]),
            )
        )
        offset += 50
    return triangles


def weld_vertices(triangles, digits=4):
    """Suelda vértices por posición redondeada y devuelve índices por triángulo."""
    index = {}
    welded = []
    for triangle in triangles:
        keys = []
        for point in triangle:
            key = tuple(round(float(value), digits) + 0.0 for value in point)
            if key not in index:
                index[key] = len(index)
            keys.append(index[key])
        welded.append(tuple(keys))
    return welded, len(index)


def edge_report(welded):
    """Conteo de aristas: libres, no-manifold y con orientación inconsistente."""
    undirected = {}
    directed = {}
    for a, b, c in welded:
        if len(set((a, b, c))) != 3:
            raise AssertionError("triángulo degenerado en la malla: %r" % ((a, b, c),))
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u <= v else (v, u)
            undirected[key] = undirected.get(key, 0) + 1
            directed[(u, v)] = directed.get((u, v), 0) + 1
    return {
        "edges": len(undirected),
        "free_edges": sorted(key for key, n in undirected.items() if n == 1),
        "non_manifold_edges": sorted(key for key, n in undirected.items() if n > 2),
        "bad_orientation": sorted(key for key, n in directed.items() if n != 1),
    }


def divergence_volume(triangles):
    """Volumen con signo por suma de tetraedros respecto del origen."""
    total = 0.0
    for a, b, c in triangles:
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return total / 6.0


# --------------------------------------------------------------- STL --------


class StlExportTest(unittest.TestCase):
    """S1 — STL binario cerrado, con volumen igual al BRep dentro de 1 %."""

    @classmethod
    def setUpClass(cls):
        cls.kernel, cls.shape = build_viga_shape()
        cls.brep_volume = cls.kernel.volume(cls.shape)
        cls.tmp = tempfile.TemporaryDirectory(prefix="hk3d-io-stl-")
        cls.path = os.path.join(cls.tmp.name, "viga_254x25_4x25_4.stl")
        cls.returned = stl_io.export_stl(cls.shape, cls.path, kernel=cls.kernel)
        cls.triangles = parse_binary_stl(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_brep_volume_is_the_beam_of_M1(self):
        self.assertAlmostEqual(self.brep_volume, VIGA_VOLUME, delta=0.1)
        self.assertAlmostEqual(self.brep_volume, 163870.6, delta=0.1)

    def test_file_is_written_in_the_temp_directory_with_all_triangles(self):
        self.assertTrue(os.path.isfile(self.path))
        self.assertEqual(os.path.realpath(self.returned), os.path.realpath(self.path))
        tessellation = self.kernel.tessellate(self.shape)
        self.assertGreater(len(tessellation.triangles), 0)
        self.assertEqual(len(self.triangles), len(tessellation.triangles))

    def test_mesh_is_closed_with_zero_free_edges(self):
        welded, vertex_count = weld_vertices(self.triangles)
        report = edge_report(welded)
        self.assertEqual(report["free_edges"], [])
        self.assertEqual(report["non_manifold_edges"], [])
        self.assertEqual(report["bad_orientation"], [])
        self.assertEqual(vertex_count, 8)  # caja 254x25.4x25.4: 8 vértices

    def test_mesh_volume_matches_brep_within_one_percent(self):
        mesh_volume = divergence_volume(self.triangles)
        self.assertGreater(mesh_volume, 0.0)
        relative = abs(mesh_volume - self.brep_volume) / self.brep_volume
        self.assertLessEqual(relative, VOLUME_REL_TOL)


# --------------------------------------------------------------- 3MF --------


def parse_3mf(path):
    """Devuelve `(unit, vertices, triangles)` del `3D/3dmodel.model`."""
    with zipfile.ZipFile(path) as archive:
        raw = archive.read("3D/3dmodel.model")
    root = ET.fromstring(raw)
    model = root if root.tag == NS_3MF + "model" else root.find(NS_3MF + "model")
    if model is None:
        raise AssertionError("no se encontró el elemento <model> en el 3MF")
    unit = model.get("unit")
    vertices = []
    triangles = []
    for mesh in model.iter(NS_3MF + "mesh"):
        for vertex in mesh.iter(NS_3MF + "vertex"):
            vertices.append(
                (float(vertex.get("x")), float(vertex.get("y")), float(vertex.get("z")))
            )
        for triangle in mesh.iter(NS_3MF + "triangle"):
            triangles.append(
                (
                    int(triangle.get("v1")),
                    int(triangle.get("v2")),
                    int(triangle.get("v3")),
                )
            )
    return unit, vertices, triangles


class ThreeMfExportTest(unittest.TestCase):
    """S1 — 3MF (ZIP) legible con las tres entradas obligatorias, en mm."""

    @classmethod
    def setUpClass(cls):
        cls.kernel, cls.shape = build_viga_shape()
        cls.brep_volume = cls.kernel.volume(cls.shape)
        cls.tmp = tempfile.TemporaryDirectory(prefix="hk3d-io-3mf-")
        cls.path = os.path.join(cls.tmp.name, "viga_254x25_4x25_4.3mf")
        cls.returned = threemf_io.export_3mf(cls.shape, cls.path, kernel=cls.kernel)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_file_exists_in_the_temp_directory(self):
        self.assertTrue(os.path.isfile(self.path))
        self.assertEqual(os.path.realpath(self.returned), os.path.realpath(self.path))

    def test_zip_has_the_three_mandatory_entries_and_is_readable(self):
        with zipfile.ZipFile(self.path) as archive:
            names = set(archive.namelist())
            for entry in THREEMF_ENTRIES:
                self.assertIn(entry, names)
            self.assertIsNone(archive.testzip())
            for entry in THREEMF_ENTRIES:
                ET.fromstring(archive.read(entry))  # XML bien formado

    def test_model_is_in_millimetres_and_its_mesh_volume_matches_brep(self):
        unit, vertices, triangles = parse_3mf(self.path)
        self.assertEqual(unit, "millimeter")
        self.assertGreater(len(triangles), 0)
        for i, j, k in triangles:
            self.assertTrue(0 <= i < len(vertices))
            self.assertTrue(0 <= j < len(vertices))
            self.assertTrue(0 <= k < len(vertices))
        points = [vertices[i] for i, j, k in triangles for i in (i, j, k)]
        # el modelo está en mm: la caja es 254 x 25.4 x 25.4
        spans = [max(p[axis] for p in points) - min(p[axis] for p in points) for axis in range(3)]
        self.assertAlmostEqual(max(spans), 254.0, delta=0.05)
        self.assertAlmostEqual(min(spans), 25.4, delta=0.05)
        mesh_volume = divergence_volume(
            [(vertices[i], vertices[j], vertices[k]) for i, j, k in triangles]
        )
        self.assertGreater(mesh_volume, 0.0)
        relative = abs(mesh_volume - self.brep_volume) / self.brep_volume
        self.assertLessEqual(relative, VOLUME_REL_TOL)

    def test_mesh_is_closed(self):
        _unit, vertices, triangles = parse_3mf(self.path)
        welded, _vertex_count = weld_vertices(
            [(vertices[i], vertices[j], vertices[k]) for i, j, k in triangles]
        )
        report = edge_report(welded)
        self.assertEqual(report["free_edges"], [])
        self.assertEqual(report["non_manifold_edges"], [])
        self.assertEqual(report["bad_orientation"], [])


if __name__ == "__main__":
    unittest.main()
