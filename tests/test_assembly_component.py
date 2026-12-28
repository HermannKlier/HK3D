# -*- coding: utf-8 -*-
"""Tests de S1 (componentes instanciados con placement) de M8."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples.viga_parametrica import beam_sketch  # noqa: E402
from hk3d.assembly.component import (  # noqa: E402
    Assembly,
    Component,
    Placement,
    load_assembly,
    save_assembly,
)
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel import shapes as _shapes  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402


def _croquis_centrado(ancho, alto):
    """Croquis rectangular `ancho × alto` centrado en el origen."""
    datos = beam_sketch(ancho, alto)
    for punto in datos["points"]:
        punto["x"] = float(punto["x"]) - ancho / 2.0
        punto["y"] = float(punto["y"]) - alto / 2.0
    return datos


def _doc_caja_centrada(ancho=20.0, alto=25.4, fondo=25.4):
    """Documento de una caja centrada en el origen (croquis + extrude + mirror)."""
    doc = Document(
        name="caja centrada",
        parameters={"B": ancho, "H": alto, "T": fondo / 2.0},
    )
    croquis = doc.add_feature(
        Feature(type="sketch", name="croquis", params=_croquis_centrado(ancho, alto))
    )
    ext = doc.add_feature(
        Feature(
            type="extrude",
            name="mitad",
            params={"depth": "T"},
            inputs=[Ref(croquis.id, "profile", "face")],
        )
    )
    doc.add_feature(
        Feature(
            type="mirror",
            name="simetria",
            params={"plane_origin": [0.0, 0.0, 0.0], "plane_normal": [0.0, 0.0, 1.0]},
            inputs=[Ref(ext.id, "body", "face")],
        )
    )
    return doc


class PlacementTest(unittest.TestCase):
    """S1 — placement rígido: matriz 4×4, traslación y rotación."""

    def test_identity_placement(self):
        matriz = Placement().matriz()
        self.assertEqual(list(matriz[0]), [1.0, 0.0, 0.0, 0.0])

    def test_translation_and_rotation_compose(self):
        p = Placement((50.0, 0.0, 0.0), (0.0, 0.0, 90.0))
        punto = p.aplicar((1.0, 0.0, 0.0))
        self.assertAlmostEqual(punto[0], 50.0, places=6)
        self.assertAlmostEqual(punto[1], 1.0, places=6)
        self.assertAlmostEqual(punto[2], 0.0, places=6)

    def test_round_trip_dict(self):
        p = Placement((1.0, 2.0, 3.0), (10.0, 20.0, 30.0))
        self.assertEqual(Placement.from_dict(p.to_dict()), p)


class ComponentesTest(unittest.TestCase):
    """S1 — varias instancias referencian la misma parte sin copiar geometría."""

    @classmethod
    def setUpClass(cls):
        cls.kernel = OccBackend()
        cls.ensamble = Assembly("dos cajas")
        cls.ensamble.add_part("caja", _doc_caja_centrada())
        cls.uno = cls.ensamble.add_component("caja", Placement(), name="uno")
        cls.dos = cls.ensamble.add_component("caja", Placement((100.0, 0.0, 0.0)), name="dos")

    def test_two_components_one_part(self):
        self.assertEqual(len(self.ensamble.components), 2)
        self.assertEqual(len(self.ensamble.parts), 1)
        self.assertEqual(self.uno.part_id, self.dos.part_id)

    def test_both_components_share_the_same_geometry(self):
        forma_uno = self.ensamble.shape_of(self.uno.id, self.kernel)
        forma_dos = self.ensamble.shape_of(self.dos.id, self.kernel)
        self.assertAlmostEqual(
            self.kernel.volume(forma_uno), self.kernel.volume(forma_dos), places=6
        )

    def test_changing_a_part_parameter_updates_both_components(self):
        doc = _doc_caja_centrada()
        ensamble = Assembly("parametrico")
        ensamble.add_part("caja", doc)
        a = ensamble.add_component("caja", Placement())
        b = ensamble.add_component("caja", Placement((100.0, 0.0, 0.0)))
        antes = [self.kernel.volume(ensamble.shape_of(c.id, self.kernel)) for c in (a, b)]
        doc.parameters["T"] = 25.4  # el doble de fondo -> el volumen sube
        despues = [self.kernel.volume(ensamble.shape_of(c.id, self.kernel)) for c in (a, b)]
        self.assertGreater(despues[0], antes[0])
        self.assertAlmostEqual(despues[0], despues[1], places=6)


class PlacementEnComponenteTest(unittest.TestCase):
    """S1 — traslación (50, 0, 0) mm + rotación 90° en Z."""

    @classmethod
    def setUpClass(cls):
        cls.kernel = OccBackend()
        cls.ensamble = Assembly("placement")
        cls.ensamble.add_part("caja", _doc_caja_centrada(20.0, 25.4, 25.4))
        cls.centrada = cls.ensamble.add_component("caja", Placement(), name="centrada")
        cls.movida = cls.ensamble.add_component(
            "caja", Placement((50.0, 0.0, 0.0), (0.0, 0.0, 90.0)), name="movida"
        )

    def test_part_is_centered_at_origin(self):
        forma = self.ensamble.shape_of(self.centrada.id, self.kernel)
        centro = self.kernel.center_of_mass(forma)
        for valor in centro:
            self.assertAlmostEqual(valor, 0.0, delta=1e-6)

    def test_rotated_translated_center_of_mass(self):
        forma = self.ensamble.shape_of(self.movida.id, self.kernel)
        centro = self.kernel.center_of_mass(forma)
        self.assertAlmostEqual(centro[0], 50.0, delta=1e-6)
        self.assertAlmostEqual(centro[1], 0.0, delta=1e-6)
        self.assertAlmostEqual(centro[2], 0.0, delta=1e-6)

    def test_rotated_bounding_box(self):
        forma = self.ensamble.shape_of(self.movida.id, self.kernel)
        xmin, ymin, zmin, xmax, ymax, zmax = _shapes.shape_bbox(forma)
        self.assertAlmostEqual(xmax - xmin, 25.4, delta=1e-6)
        self.assertAlmostEqual(ymax - ymin, 20.0, delta=1e-6)
        self.assertAlmostEqual(zmax - zmin, 25.4, delta=1e-6)


class SerializacionTest(unittest.TestCase):
    """S1 — el ensamble hace round-trip en hk3d/1."""

    def test_save_load_round_trip(self):
        ensamble = Assembly("serializable")
        ensamble.add_part("caja", _doc_caja_centrada())
        componente = ensamble.add_component(
            "caja", Placement((10.0, 20.0, 30.0), (0.0, 0.0, 45.0)), name="c1"
        )
        ensamble.ground = componente.id
        tmp = tempfile.mkdtemp(prefix="hk3d-asm-")
        ruta = os.path.join(tmp, "ensamble.hk3d")
        save_assembly(ensamble, ruta)
        cargado = load_assembly(ruta)
        self.assertEqual(cargado.to_dict(), ensamble.to_dict())


if __name__ == "__main__":
    unittest.main()
