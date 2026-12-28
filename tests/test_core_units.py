# -*- coding: utf-8 -*-
"""Tests de unidades internas (S8): mm, deg, N, MPa y conversiones de presentación."""

import unittest

from hk3d.core import units
from hk3d.core.units import to_deg, to_mm


class InternalUnitsTest(unittest.TestCase):
    def test_internal_units_are_mm_deg_n_mpa(self):
        self.assertEqual(units.LENGTH, "mm")
        self.assertEqual(units.ANGLE, "deg")
        self.assertEqual(units.FORCE, "N")
        self.assertEqual(units.STRESS, "MPa")
        self.assertEqual(
            units.INTERNAL_UNITS,
            {"length": "mm", "angle": "deg", "force": "N", "stress": "MPa"},
        )

    def test_to_mm_default_unit_is_mm(self):
        self.assertEqual(to_mm(3.5), 3.5)
        self.assertEqual(to_mm(3.5, "mm"), 3.5)

    def test_to_mm_inch_is_exact(self):
        self.assertEqual(to_mm(1.0, "in"), 25.4)

    def test_to_mm_other_units(self):
        self.assertEqual(to_mm(1.0, "cm"), 10.0)
        self.assertEqual(to_mm(1.0, "m"), 1000.0)
        self.assertEqual(to_mm(1.0, "ft"), 304.8)
        self.assertEqual(to_mm(2.0, "um"), 0.002)

    def test_to_mm_unknown_unit_raises_value_error(self):
        with self.assertRaises(ValueError) as cm:
            to_mm(1.0, "pulgada")
        self.assertIn("pulgada", str(cm.exception))

    def test_to_deg_identity(self):
        self.assertEqual(to_deg(30.0), 30.0)
        self.assertEqual(to_deg(30.0, "deg"), 30.0)

    def test_to_deg_from_rad(self):
        self.assertAlmostEqual(to_deg(1.0, "rad"), 57.29577951308232, delta=1e-9)

    def test_to_deg_unknown_unit_raises_value_error(self):
        with self.assertRaises(ValueError) as cm:
            to_deg(1.0, "vuelta")
        self.assertIn("vuelta", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
