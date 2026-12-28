# -*- coding: utf-8 -*-
"""Tests de S3 (loop de reparación con el error de recompute) de M7."""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.ai.repair import build_document  # noqa: E402
from tests.test_ai_feature_dsl import dsl_viga  # noqa: E402


class TraductorGuion(object):
    """Traductor determinista: devuelve el DSL del guion según el intento."""

    def __init__(self, guion):
        self.guion = list(guion)
        self.llamadas = []

    def __call__(self, nl_text, error):
        self.llamadas.append(error)
        indice = min(len(self.llamadas) - 1, len(self.guion) - 1)
        return self.guion[indice]


class ReparacionTest(unittest.TestCase):
    """S3 — el loop reinyecta el error real y converge o se detiene."""

    def test_converges_in_two_attempts_with_real_error_feedback(self):
        malo = dsl_viga()
        malo["features"][1]["inputs"] = ["croquis-que-no-existe"]
        bueno = dsl_viga()
        traductor = TraductorGuion([malo, bueno])
        resultado = build_document("viga de 300 mm", traductor, max_attempts=3)

        self.assertTrue(resultado.ok)
        self.assertIsNotNone(resultado.document)
        self.assertEqual(resultado.attempts_count, 2)
        self.assertEqual(len(resultado.attempts), 2)
        self.assertFalse(resultado.attempts[0]["ok"])
        self.assertTrue(resultado.attempts[1]["ok"])

        primer_error = resultado.attempts[0]["error"]
        self.assertEqual(primer_error["type"], "ValidationError")
        self.assertIn("croquis-que-no-existe", primer_error["message"])
        for clave in ("type", "message", "feature_id", "topo_id", "params"):
            self.assertIn(clave, primer_error)

        # El segundo llamado al traductor recibió el error estructurado real.
        self.assertIsNone(traductor.llamadas[0])
        self.assertEqual(traductor.llamadas[1]["type"], "ValidationError")

    def test_always_failing_translator_stops_at_max_attempts(self):
        malo = dsl_viga()
        malo["features"][1]["type"] = "inventada"
        traductor = TraductorGuion([malo])
        resultado = build_document("cualquier cosa", traductor, max_attempts=3)

        self.assertFalse(resultado.ok)
        self.assertIsNone(resultado.document)
        self.assertEqual(len(resultado.attempts), 3)
        self.assertEqual(resultado.attempts_count, 3)
        self.assertEqual(len(traductor.llamadas), 3)
        self.assertEqual(resultado.final_error["type"], "ValidationError")
        self.assertIn("inventada", resultado.final_error["message"])

    def test_reinjected_error_is_the_real_expression_error(self):
        malo = dsl_viga()
        malo["features"][1]["params"]["depth"] = "__import__('os')"
        bueno = dsl_viga()
        traductor = TraductorGuion([malo, bueno])
        resultado = build_document("viga", traductor, max_attempts=3)

        self.assertTrue(resultado.ok)
        error = resultado.attempts[0]["error"]
        self.assertEqual(error["type"], "ExpressionError")
        self.assertIn("__import__", error["message"])
        self.assertEqual(traductor.llamadas[1]["message"], error["message"])

    def test_reinjected_error_carries_params_of_the_culprit_feature(self):
        malo = dsl_viga()
        malo["features"][1]["params"]["depth"] = "NO_EXISTE"
        traductor = TraductorGuion([malo, dsl_viga()])
        resultado = build_document("viga", traductor, max_attempts=3)
        error = resultado.attempts[0]["error"]
        self.assertEqual(error["type"], "ExpressionError")
        self.assertIsNotNone(error["params"])

    def test_attempts_registry_has_dsl_and_flags(self):
        traductor = TraductorGuion([dsl_viga()])
        resultado = build_document("viga", traductor, max_attempts=3)
        self.assertEqual(resultado.attempts_count, 1)
        registro = resultado.attempts[0]
        self.assertEqual(registro["attempt"], 1)
        self.assertTrue(registro["ok"])
        self.assertIsNone(registro["error"])
        self.assertIn("features", registro["dsl"])


if __name__ == "__main__":
    unittest.main()
