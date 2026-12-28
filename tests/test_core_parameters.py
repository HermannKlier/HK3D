# -*- coding: utf-8 -*-
"""Tests del evaluador seguro de expresiones de parámetros (S8)."""

import unittest

from hk3d.core.errors import ExpressionError, ParameterCycle
from hk3d.core.parameters import ALLOWED_FUNCTIONS, evaluate, evaluate_parameters


class EvaluateTest(unittest.TestCase):
    def test_spec_examples_exact(self):
        params = {"L": 254.0, "H": 25.4}
        self.assertEqual(evaluate("L/2", params), 127.0)
        self.assertEqual(evaluate("H*2", params), 50.8)

    def test_literal_and_numeric_input(self):
        self.assertEqual(evaluate("254", {}), 254.0)
        self.assertIsInstance(evaluate("254", {}), float)
        self.assertEqual(evaluate(25.4, {}), 25.4)
        self.assertEqual(evaluate("2 + 3 * 4", {}), 14.0)
        self.assertEqual(evaluate("(2 + 3) * 4", {}), 20.0)
        self.assertEqual(evaluate("2 ** 3", {}), 8.0)
        self.assertEqual(evaluate("-L/4", {"L": 254.0}), -63.5)

    def test_allowed_functions(self):
        self.assertEqual(set(ALLOWED_FUNCTIONS), {"min", "max", "sqrt", "sin", "cos", "tan", "abs"})
        self.assertEqual(evaluate("min(3, 7)", {}), 3.0)
        self.assertEqual(evaluate("max(3, 7, 5)", {}), 7.0)
        self.assertEqual(evaluate("sqrt(9)", {}), 3.0)
        self.assertEqual(evaluate("abs(-2.5)", {}), 2.5)
        # Ángulos en grados (unidad interna de ángulo = deg).
        self.assertAlmostEqual(evaluate("sin(30)", {}), 0.5, delta=1e-12)
        self.assertAlmostEqual(evaluate("cos(60)", {}), 0.5, delta=1e-12)
        self.assertAlmostEqual(evaluate("tan(45)", {}), 1.0, delta=1e-12)

    def test_expression_referencing_other_parameters(self):
        params = {"L": 254.0, "H": 25.4, "D": "L/2", "E": "sqrt(D**2 + H**2)"}
        self.assertEqual(evaluate("D", params), 127.0)
        self.assertAlmostEqual(evaluate("E", params), ((127.0 ** 2 + 25.4 ** 2) ** 0.5), delta=1e-12)

    def test_evaluate_parameters_resolves_all(self):
        params = {"L": 254.0, "H": 25.4, "W": "L/2", "T": "H*2"}
        out = evaluate_parameters(params)
        self.assertEqual(out, {"L": 254.0, "H": 25.4, "W": 127.0, "T": 50.8})
        self.assertTrue(all(isinstance(v, float) for v in out.values()))
        self.assertEqual(evaluate_parameters({}), {})

    def test_unknown_name_raises_expression_error_naming_identifier(self):
        with self.assertRaises(ExpressionError) as cm:
            evaluate("Q + 1", {"L": 2.0})
        self.assertIn("Q", str(cm.exception))

    def test_unknown_name_inside_evaluate_parameters(self):
        with self.assertRaises(ExpressionError) as cm:
            evaluate_parameters({"L": "Z*2"})
        self.assertIn("Z", str(cm.exception))

    def test_dunder_import_raises_expression_error(self):
        with self.assertRaises(ExpressionError) as cm:
            evaluate("__import__('os')", {"L": 2.0})
        self.assertIn("__import__", str(cm.exception))

    def test_attribute_access_raises_expression_error(self):
        with self.assertRaises(ExpressionError) as cm:
            evaluate("L.__class__", {"L": 2.0})
        self.assertIn("__class__", str(cm.exception))

    def test_unknown_function_raises_expression_error(self):
        with self.assertRaises(ExpressionError) as cm:
            evaluate("eval('1')", {})
        self.assertIn("eval", str(cm.exception))

    def test_text_not_expressible_raises_expression_error(self):
        for bad in ["hola mundo", "L +", "", "   ", "'abc'", "L if L else 1", "[1, 2]", "True", "1 < 2"]:
            with self.assertRaises(ExpressionError, msg=bad):
                evaluate(bad, {"L": 2.0})

    def test_bad_arity_and_zero_division_raise_expression_error(self):
        for bad in ["sqrt()", "sqrt(1, 2)", "min()", "1/0", "sqrt(-1)"]:
            with self.assertRaises(ExpressionError, msg=bad):
                evaluate(bad, {})

    def test_self_reference_raises_parameter_cycle(self):
        with self.assertRaises(ParameterCycle):
            evaluate_parameters({"A": "A"})
        with self.assertRaises(ParameterCycle):
            evaluate("A", {"A": "A*2"})

    def test_indirect_reference_raises_parameter_cycle(self):
        with self.assertRaises(ParameterCycle) as cm:
            evaluate_parameters({"A": "B", "B": "A"})
        msg = str(cm.exception)
        self.assertIn("A", msg)
        self.assertIn("B", msg)

    def test_deep_cycle_raises_parameter_cycle(self):
        with self.assertRaises(ParameterCycle):
            evaluate_parameters({"A": "B+1", "B": "C+1", "C": "A+1"})


if __name__ == "__main__":
    unittest.main()
