# -*- coding: utf-8 -*-
"""Tests de S3 (malla automática con refinamiento en concentradores)."""

import math
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.fea import intent, mesher  # noqa: E402
from hk3d.kernel import shapes as _shapes  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402

MESH_SIZE = 5.0
RADIO_FILLET = 2.0


def _viga_con_fillet():
    """Viga 254×25.4×25.4 con un fillet de radio 2 mm en una arista."""
    kernel = OccBackend()
    caja = kernel.make_box(254.0, 25.4, 25.4)
    aristas = _shapes.unique_subshapes(caja, "edge")
    forma = kernel.fillet(caja, [aristas[0]], RADIO_FILLET)
    return kernel, forma


def _leer_inp(ruta):
    """{node_id: (x,y,z)} y lista de elementos C3D10 (ids de nodos)."""
    nodos = {}
    elementos = []
    leyendo_nodos = False
    leyendo_elementos = False
    with open(ruta, encoding="utf-8") as fh:
        for linea in fh:
            linea = linea.strip()
            if linea.startswith("**"):
                continue
            if linea.startswith("*NODE"):
                leyendo_nodos, leyendo_elementos = True, False
                continue
            if linea.startswith("*ELEMENT"):
                leyendo_nodos, leyendo_elementos = False, True
                continue
            if linea.startswith("*"):
                leyendo_nodos, leyendo_elementos = False, False
                continue
            if not linea:
                continue
            partes = linea.split(",")
            if leyendo_nodos and len(partes) == 4:
                nodos[int(partes[0])] = (float(partes[1]), float(partes[2]), float(partes[3]))
            elif leyendo_elementos and len(partes) >= 5:
                elementos.append([int(v) for v in partes[1:]])
    return nodos, elementos


def _en_banda(nodos, elementos, esfera):
    """Elementos cuyo centroide cae dentro de la esfera (x, y, z, radio, size)."""
    x, y, z, radio, _tamano = esfera
    dentro = 0
    for elemento in elementos:
        esquinas = [nodos[i] for i in elemento[:4]]
        cx = sum(p[0] for p in esquinas) / 4.0
        cy = sum(p[1] for p in esquinas) / 4.0
        cz = sum(p[2] for p in esquinas) / 4.0
        if math.sqrt((cx - x) ** 2 + (cy - y) ** 2 + (cz - z) ** 2) <= radio:
            dentro += 1
    return dentro


class ConcentradoresTest(unittest.TestCase):
    """S3 — `intent.local_sizes` pide ≤ 0.25 × global en la banda del fillet."""

    @classmethod
    def setUpClass(cls):
        cls.kernel, cls.shape = _viga_con_fillet()
        cls.esferas = intent.local_sizes(cls.shape, MESH_SIZE)

    def test_fillet_is_detected(self):
        self.assertTrue(self.esferas, "no se detectó ningún concentrador en la viga con fillet")

    def test_local_size_is_at_most_a_quarter_of_global(self):
        for esfera in self.esferas:
            self.assertLessEqual(esfera[4], 0.25 * MESH_SIZE + 1e-9)

    def test_no_concentrators_in_a_plain_box(self):
        caja = self.kernel.make_box(50.0, 20.0, 20.0)
        self.assertEqual(intent.local_sizes(caja, MESH_SIZE), [])


class RefinamientoDeMallaTest(unittest.TestCase):
    """S3 — la malla refinada tiene ≥ 2× elementos en la banda y mantiene el global."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hk3d-fea-refine-")
        cls.kernel, forma = _viga_con_fillet()
        step = os.path.join(cls.tmp, "viga_fillet.step")
        cls.kernel.export_step(forma, step)
        cls.esferas = intent.local_sizes(forma, MESH_SIZE)

        base_inp = os.path.join(cls.tmp, "base.inp")
        ref_inp = os.path.join(cls.tmp, "refinada.inp")
        cls.info_base = mesher.mesh(step, base_inp, tamano_malla=MESH_SIZE)
        cls.info_ref = mesher.mesh(
            step, ref_inp, tamano_malla=MESH_SIZE, tamano_local=cls.esferas or None
        )
        cls.nodos_base, cls.elems_base = _leer_inp(base_inp)
        cls.nodos_ref, cls.elems_ref = _leer_inp(ref_inp)

    def test_refined_mesh_has_twice_the_elements_in_the_band(self):
        esfera = self.esferas[0]
        base = _en_banda(self.nodos_base, self.elems_base, esfera)
        refinada = _en_banda(self.nodos_ref, self.elems_ref, esfera)
        self.assertGreater(base, 0)
        self.assertGreaterEqual(refinada, 2 * base)

    def test_outside_the_band_size_stays_global(self):
        # Fuera de la banda los elementos no se multiplican (≤ 1.5× lo base).
        total_base = len(self.elems_base)
        total_ref = len(self.elems_ref)
        base_banda = _en_banda(self.nodos_base, self.elems_base, self.esferas[0])
        ref_banda = _en_banda(self.nodos_ref, self.elems_ref, self.esferas[0])
        fuera_base = total_base - base_banda
        fuera_ref = total_ref - ref_banda
        self.assertLessEqual(fuera_ref, max(1.5 * fuera_base, fuera_base + 10))

    def test_refined_element_edges_in_the_band_are_shorter(self):
        esfera = self.esferas[0]
        x, y, z, radio, tamano = esfera

        def arista_media(nodos, elementos):
            largos = []
            for elemento in elementos:
                esquinas = [nodos[i] for i in elemento[:4]]
                cx = sum(p[0] for p in esquinas) / 4.0
                cy = sum(p[1] for p in esquinas) / 4.0
                cz = sum(p[2] for p in esquinas) / 4.0
                if math.sqrt((cx - x) ** 2 + (cy - y) ** 2 + (cz - z) ** 2) <= radio:
                    largos.append(math.dist(esquinas[0], esquinas[1]))
            return sum(largos) / len(largos) if largos else float("inf")

        self.assertLess(arista_media(self.nodos_ref, self.elems_ref),
                        arista_media(self.nodos_base, self.elems_base))
        self.assertLessEqual(arista_media(self.nodos_ref, self.elems_ref), tamano * 1.5)


if __name__ == "__main__":
    unittest.main()
