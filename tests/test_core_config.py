# -*- coding: utf-8 -*-
"""Tests de S4 (configuraciones por tabla de parámetros) de M8."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples.viga_parametrica import build_viga_document  # noqa: E402
from hk3d.core.config import ConfigTable, load_table, save_table  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402


def _tabla(filas):
    doc = build_viga_document()[0]
    return ConfigTable(doc, ["L", "B", "H"], filas)


class TablaConfiguracionesTest(unittest.TestCase):
    """S4 — 3 filas → 3 configuraciones con hash propio, todas recomputan."""

    @classmethod
    def setUpClass(cls):
        cls.kernel = OccBackend()
        cls.tabla = _tabla(
            [
                [254.0, 25.4, 25.4],
                [300.0, 25.4, 25.4],
                [254.0, 30.0, 25.4],
            ]
        )
        cls.configuraciones = cls.tabla.configurations(cls.kernel)

    def test_three_rows_give_three_configurations(self):
        self.assertEqual(len(self.configuraciones), 3)
        self.assertTrue(all(c.recomputed for c in self.configuraciones))
        self.assertTrue(all(c.error is None for c in self.configuraciones))

    def test_each_configuration_has_its_own_geometry_hash(self):
        hashes = [c.geometry_hash for c in self.configuraciones]
        self.assertTrue(all(hashes))
        self.assertEqual(len(set(hashes)), 3)

    def test_volumes_differ_between_configurations(self):
        volumenes = [c.volume_mm3 for c in self.configuraciones]
        self.assertAlmostEqual(volumenes[0], 254.0 * 25.4 * 25.4, delta=0.1)
        self.assertAlmostEqual(volumenes[1], 300.0 * 25.4 * 25.4, delta=0.1)
        self.assertAlmostEqual(volumenes[2], 254.0 * 30.0 * 25.4, delta=0.1)

    def test_each_configuration_exports_step_with_same_volume(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-cfg-step-")
        for configuracion in self.configuraciones:
            ruta = os.path.join(tmp, "cfg_%d.step" % configuracion.row)
            self.kernel.export_step(configuracion.document, ruta) if False else None
        # El export se hace sobre la geometría recomputada de cada configuración
        from hk3d.core.graph import recompute

        for configuracion in self.configuraciones:
            reporte = recompute(configuracion.document, self.kernel)
            forma = [
                r.shape for r in reporte.values()
                if r.shape is not None and not isinstance(r.shape, (list, tuple, dict))
            ][-1]
            ruta = os.path.join(tmp, "cfg_%d.step" % configuracion.row)
            self.kernel.export_step(forma, ruta)
            reimportado = self.kernel.import_step(ruta)
            self.assertAlmostEqual(
                self.kernel.volume(reimportado), configuracion.volume_mm3, delta=0.1
            )


class FilaRotaTest(unittest.TestCase):
    """S4 — una fila que rompe el recompute se reporta con su número."""

    def test_broken_row_is_reported_and_others_resolve(self):
        tabla = _tabla(
            [
                [254.0, 25.4, 25.4],
                [0.0, 25.4, 25.4],
                [300.0, 25.4, 25.4],
            ]
        )
        configuraciones = tabla.configurations(OccBackend())
        self.assertEqual(len(configuraciones), 3)
        self.assertTrue(configuraciones[0].recomputed)
        self.assertFalse(configuraciones[1].recomputed)
        self.assertIsNotNone(configuraciones[1].error)
        self.assertEqual(configuraciones[1].error["row"], 2)
        self.assertIn("message", configuraciones[1].error)
        self.assertTrue(configuraciones[2].recomputed)
        self.assertIsNone(configuraciones[2].error)


class SerializacionTablaTest(unittest.TestCase):
    """S4 — la tabla se serializa en hk3d/1 y hace round-trip."""

    def test_save_load_round_trip(self):
        tabla = _tabla([[254.0, 25.4, 25.4], [300.0, 25.4, 25.4]])
        tmp = tempfile.mkdtemp(prefix="hk3d-cfg-")
        ruta = os.path.join(tmp, "tabla.hk3d")
        save_table(tabla, ruta)
        cargada = load_table(ruta)
        self.assertEqual(cargada.to_dict(), tabla.to_dict())
        self.assertEqual(cargada.headers, ["L", "B", "H"])
        self.assertEqual(len(cargada.rows), 2)

    def test_row_with_wrong_width_is_rejected(self):
        doc = build_viga_document()[0]
        with self.assertRaises(ValueError):
            ConfigTable(doc, ["L", "B", "H"], [[254.0, 25.4]])


if __name__ == "__main__":
    unittest.main()
