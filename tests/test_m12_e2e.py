# -*- coding: utf-8 -*-
"""Tests de M12 (S6): serialización, hash y STEP de superficie + espesor."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature, geometry_hash  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.kernel.shapes import shape_kind  # noqa: E402


def _croquis(lado, z):
    puntos = [(0.0, 0.0), (lado, 0.0), (lado, lado), (0.0, lado)]
    datos = {
        "points": [
            {"id": "p%d" % i, "x": x, "y": y, "fixed": (i == 0)}
            for i, (x, y) in enumerate(puntos)
        ],
        "entities": [
            {"id": "L%d" % i, "type": "line", "p1": "p%d" % i, "p2": "p%d" % ((i + 1) % 4)}
            for i in range(4)
        ],
        "constraints": [],
        "plane": {
            "name": "XY",
            "origin": [0.0, 0.0, float(z)],
            "normal": [0.0, 0.0, 1.0],
            "x_axis": [1.0, 0.0, 0.0],
        },
    }
    return Feature(type="sketch", name="croquis z=%g" % z, params=datos)


def _documento(espesor=1.0):
    """Manto lateral 20x20x20 con espesor hacia dentro (sólido anular 1520 mm³)."""
    doc = Document(name="m12-e2e")
    base = doc.add_feature(_croquis(20.0, 0.0))
    tope = doc.add_feature(_croquis(20.0, 20.0))
    manto = doc.add_feature(
        Feature(
            type="surface_loft",
            name="manto",
            params={"ruled": {"value": True}},
            inputs=[Ref(base.id, "profile", "face"), Ref(tope.id, "profile", "face")],
        )
    )
    doc.add_feature(
        Feature(
            type="thickness",
            name="espesor",
            params={"thickness": espesor, "direction": {"kind": "in"}},
            inputs=[Ref(manto.id, "body", "face")],
        )
    )
    return doc


class M12EndToEndTest(unittest.TestCase):
    """S6 — documento con superficie + espesor: roundtrip, hash y STEP."""

    def test_roundtrip_del_documento(self):
        doc = _documento()
        serializado = doc.to_dict()
        reconstruido = Document.from_dict(serializado)
        self.assertEqual(len(reconstruido.features), len(doc.features))
        tipos_original = sorted(f.type for f in doc.features.values())
        tipos_nuevo = sorted(f.type for f in reconstruido.features.values())
        self.assertEqual(tipos_original, tipos_nuevo)
        kernel = OccBackend()
        reporte = recompute(reconstruido, kernel)
        solidos = [
            r.shape for r in reporte.values() if r.shape is not None and not isinstance(r.shape, list)
        ]
        espesor = solidos[-1]
        self.assertEqual(shape_kind(espesor), "solid")
        self.assertAlmostEqual(kernel.volume(espesor), 1520.0, delta=1520.0 * 0.005)

    def test_hash_estable_y_sensible_al_espesor(self):
        kernel = OccBackend()
        doc = _documento(espesor=1.0)
        h1 = geometry_hash(doc, kernel)
        h2 = geometry_hash(doc, kernel)
        self.assertEqual(h1, h2)
        otro = _documento(espesor=2.0)
        h3 = geometry_hash(otro, kernel)
        self.assertNotEqual(h1, h3)

    def test_step_conserva_el_volumen(self):
        kernel = OccBackend()
        doc = _documento(espesor=1.0)
        reporte = recompute(doc, kernel)
        solidos = [
            r.shape for r in reporte.values() if r.shape is not None and not isinstance(r.shape, list)
        ]
        espesor = solidos[-1]
        volumen = kernel.volume(espesor)
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "m12.step")
            kernel.export_step(espesor, ruta)
            self.assertTrue(os.path.exists(ruta))
            reimportado = kernel.import_step(ruta)
        self.assertAlmostEqual(kernel.volume(reimportado), volumen, delta=volumen * 0.001)
        self.assertTrue(kernel.validate(reimportado))


if __name__ == "__main__":
    unittest.main()
