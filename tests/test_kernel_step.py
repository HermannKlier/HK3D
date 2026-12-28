# -*- coding: utf-8 -*-
"""Tests de export/import STEP con reimport validado (M3: S5).

Criterios:
- viga 254×25.4×25.4 → STEP → reimport: `validate() is True`, 1 sólido y
  volumen 163870.6 mm³ (±0.1);
- el shape reimportado sirve como input de una feature posterior (`hole`);
- si el reimport no cumple (geometría inválida, otro número de sólidos o volumen
  distinto fuera de 1e-6 relativo) se lanza `StepRoundTripError` con el volumen
  original y el reimportado.

Depende de: hk3d/kernel/{step,occ,shapes}.py.
"""

import math
import os
import tempfile
import unittest

from hk3d.kernel.occ import OccBackend
from hk3d.kernel.step import (
    ROUND_TRIP_REL_TOL,
    StepRoundTripError,
    check_round_trip,
    count_solids,
    export_step,
    import_step,
)

#: Volumen de la viga 254 × 25.4 × 25.4 mm (mm³).
BEAM_VOLUME = 254.0 * 25.4 * 25.4


class _BadReimportKernel(object):
    """Kernel de prueba: exporta de verdad pero reimporta otra cosa."""

    def __init__(self, replacement):
        self._real = OccBackend()
        self._replacement = replacement

    def export_step(self, shape, path):
        return self._real.export_step(shape, path)

    def import_step(self, path):
        return self._replacement

    def volume(self, shape):
        return self._real.volume(shape)

    def validate(self, shape):
        return self._real.validate(shape)


class _InvalidReimportKernel(_BadReimportKernel):
    """Kernel de prueba cuyo reimport no pasa `validate()`."""

    def validate(self, shape):
        return False


class StepRoundTripTest(unittest.TestCase):
    """S5 — ida y vuelta STEP validada con el backend OCCT real."""

    def setUp(self):
        self.kernel = OccBackend()
        self.beam = self.kernel.make_box(254.0, 25.4, 25.4)
        self.tmp = tempfile.mkdtemp(prefix="hk3d-step-test-")
        self.addCleanup(self._cleanup)
        self.path = os.path.join(self.tmp, "viga.step")

    def _cleanup(self):
        # El directorio temporal es de `tempfile` (fuera del worktree).
        for name in os.listdir(self.tmp):
            os.remove(os.path.join(self.tmp, name))
        os.rmdir(self.tmp)

    def test_roundtrip_beam_volume_solids_and_validation(self):
        reimported = export_step(self.beam, self.path, kernel=self.kernel)
        self.assertTrue(os.path.isfile(self.path))
        self.assertIs(self.kernel.validate(reimported), True)
        self.assertEqual(count_solids(reimported), 1)
        self.assertAlmostEqual(self.kernel.volume(reimported), BEAM_VOLUME, delta=0.1)
        self.assertAlmostEqual(self.kernel.volume(reimported), 163870.6, delta=0.1)

    def test_import_step_returns_a_valid_shape(self):
        self.kernel.export_step(self.beam, self.path)
        shape = import_step(self.path, kernel=self.kernel)
        self.assertIs(self.kernel.validate(shape), True)
        self.assertAlmostEqual(self.kernel.volume(shape), BEAM_VOLUME, delta=0.1)

    def test_reimported_shape_is_the_input_of_a_hole_feature(self):
        reimported = export_step(self.beam, self.path, kernel=self.kernel)
        # Agujero Ø10 pasante en el espesor (eje Z) centrado en la viga.
        holed = self.kernel.hole(reimported, (127.0, 12.7, 26.4), (0.0, 0.0, -1.0), 10.0, 28.4)
        expected = BEAM_VOLUME - math.pi * 5.0 ** 2 * 25.4
        self.assertIs(self.kernel.validate(holed), True)
        self.assertAlmostEqual(self.kernel.volume(holed), expected, delta=0.1)

    def test_rel_tolerance_is_one_part_per_million(self):
        self.assertEqual(ROUND_TRIP_REL_TOL, 1e-6)

    def test_check_round_trip_accepts_the_same_geometry(self):
        reimported = export_step(self.beam, self.path, kernel=self.kernel)
        checked = check_round_trip(self.beam, reimported, kernel=self.kernel)
        self.assertIs(checked, reimported)

    def test_check_round_trip_rejects_a_different_volume_with_both_volumes(self):
        other = self.kernel.make_box(10.0, 10.0, 10.0)
        with self.assertRaises(StepRoundTripError) as cm:
            check_round_trip(self.beam, other, kernel=self.kernel)
        exc = cm.exception
        self.assertAlmostEqual(exc.original_volume, BEAM_VOLUME, delta=1e-6)
        self.assertAlmostEqual(exc.reimported_volume, 1000.0, delta=1e-6)
        self.assertIn("163870", str(exc))
        self.assertIn("1000", str(exc))

    def test_check_round_trip_rejects_a_different_solid_count(self):
        two = self.kernel.boolean(
            "fuse",
            self.kernel.make_box(10.0, 10.0, 10.0),
            self.kernel.make_box(10.0, 10.0, 10.0, origin=(50.0, 0.0, 0.0)),
        )
        single = self.kernel.make_box(10.0, 10.0, 10.0)
        with self.assertRaises(StepRoundTripError) as cm:
            check_round_trip(single, two, kernel=self.kernel)
        exc = cm.exception
        self.assertEqual(exc.solids, (1, 2))
        self.assertAlmostEqual(exc.original_volume, 1000.0, delta=1e-6)
        self.assertAlmostEqual(exc.reimported_volume, 2000.0, delta=1e-6)

    def test_wrong_volume_after_reimport_raises_step_round_trip_error(self):
        replacement = self.kernel.make_box(10.0, 10.0, 10.0)
        kernel = _BadReimportKernel(replacement)
        with self.assertRaises(StepRoundTripError) as cm:
            export_step(self.beam, self.path, kernel=kernel)
        exc = cm.exception
        self.assertAlmostEqual(exc.original_volume, BEAM_VOLUME, delta=1e-6)
        self.assertAlmostEqual(exc.reimported_volume, 1000.0, delta=1e-6)
        self.assertEqual(exc.path, str(self.path))

    def test_invalid_reimported_shape_raises_step_round_trip_error(self):
        kernel = _InvalidReimportKernel(self.kernel.make_box(254.0, 25.4, 25.4))
        with self.assertRaises(StepRoundTripError) as cm:
            export_step(self.beam, self.path, kernel=kernel)
        self.assertIn("validate", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
