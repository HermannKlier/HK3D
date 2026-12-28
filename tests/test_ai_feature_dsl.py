# -*- coding: utf-8 -*-
"""Tests de S2 (NL → grafo de features paramétrico, no malla) de M7."""

import json
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples.viga_parametrica import beam_sketch  # noqa: E402
from hk3d.ai import feature_dsl  # noqa: E402
from hk3d.ai.feature_dsl import ValidationError, build_document, validate_dsl  # noqa: E402
from hk3d.core.errors import ExpressionError  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.serialize import load, save  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402


def dsl_viga(largo=300.0, base=25.4, altura=25.4):
    """DSL válido de la viga: croquis + extrude con expresiones."""
    return {
        "name": "viga DSL",
        "parameters": {"L": largo, "B": base, "H": altura},
        "features": [
            {"name": "croquis", "type": "sketch", "params": beam_sketch(base, altura)},
            {
                "name": "viga",
                "type": "extrude",
                "params": {"depth": "L"},
                "inputs": ["croquis"],
            },
        ],
    }


class DslValidoTest(unittest.TestCase):
    """S2 — un DSL válido construye un Document que recomputa y persiste."""

    def test_valid_dsl_builds_a_recomputable_document(self):
        documento = build_document(dsl_viga())
        kernel = OccBackend()
        reporte = recompute(documento, kernel)
        self.assertEqual(len(reporte), 2)
        self.assertEqual(reporte.broken_refs, [])
        self.assertEqual(sorted(reporte), sorted(documento.features))
        for resultado in reporte.values():
            self.assertIsNotNone(resultado.shape)

    def test_document_survives_save_load(self):
        documento = build_document(dsl_viga())
        tmp = tempfile.mkdtemp(prefix="hk3d-ai-dsl-")
        ruta = os.path.join(tmp, "viga.hk3d")
        save(documento, ruta)
        cargado = load(ruta)
        self.assertEqual(cargado.to_dict(), documento.to_dict())

    def test_document_has_no_mesh_keys(self):
        texto = json.dumps(build_document(dsl_viga()).to_dict()).lower()
        for prohibida in ('"mesh"', '"vertices"', '"triangles"', '"faces"', '"stl"'):
            self.assertNotIn(prohibida, texto)

    def test_validate_dsl_returns_the_same_structure(self):
        dsl = dsl_viga()
        self.assertIs(validate_dsl(dsl), dsl)


class DslRechazaMallaTest(unittest.TestCase):
    """S2 — la malla se rechaza con ValidationError nombrando la clave."""

    def test_mesh_key_is_rejected(self):
        dsl = dsl_viga()
        dsl["features"][1]["params"]["mesh"] = [[0.0, 0.0, 0.0]]
        with self.assertRaises(ValidationError) as cm:
            build_document(dsl)
        self.assertIn("mesh", str(cm.exception))

    def test_vertices_key_is_rejected(self):
        dsl = dsl_viga()
        dsl["features"][1]["params"]["vertices"] = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]
        with self.assertRaises(ValidationError) as cm:
            build_document(dsl)
        self.assertIn("vertices", str(cm.exception))

    def test_triangles_key_is_rejected(self):
        dsl = dsl_viga()
        dsl["triangles"] = [[0, 1, 2]]
        with self.assertRaises(ValidationError) as cm:
            build_document(dsl)
        self.assertIn("triangles", str(cm.exception))

    def test_stl_text_is_rejected(self):
        dsl = dsl_viga()
        dsl["features"][1]["params"]["nota"] = "solid viga\n facet normal 0 0 1"
        with self.assertRaises(ValidationError) as cm:
            build_document(dsl)
        self.assertIn("stl", str(cm.exception).lower())

    def test_prohibited_keys_helper(self):
        self.assertEqual(feature_dsl.clavos_prohibidos(dsl_viga()), [])
        self.assertEqual(
            feature_dsl.clavos_prohibidos({"a": {"mesh": []}}), ["mesh"]
        )


class DslRechazaTipoYExpresionesTest(unittest.TestCase):
    """S2 — tipo desconocido y expresiones no seguras se rechazan."""

    def test_unknown_type_is_rejected_naming_it(self):
        dsl = dsl_viga()
        dsl["features"][1]["type"] = "tornillo"
        with self.assertRaises(ValidationError) as cm:
            build_document(dsl)
        self.assertIn("tornillo", str(cm.exception))

    def test_unsafe_expression_is_rejected(self):
        dsl = dsl_viga()
        dsl["features"][1]["params"]["depth"] = "__import__('os')"
        with self.assertRaises(ExpressionError):
            build_document(dsl)

    def test_unknown_parameter_name_is_rejected(self):
        dsl = dsl_viga()
        dsl["features"][1]["params"]["depth"] = "NO_EXISTE"
        with self.assertRaises(ExpressionError):
            build_document(dsl)

    def test_unknown_input_name_is_rejected(self):
        dsl = dsl_viga()
        dsl["features"][1]["inputs"] = ["no-existe"]
        with self.assertRaises(ValidationError) as cm:
            build_document(dsl)
        self.assertIn("no-existe", str(cm.exception))

    def test_empty_features_is_rejected(self):
        with self.assertRaises(ValidationError):
            build_document({"name": "vacio", "parameters": {}, "features": []})

    def test_feature_without_name_is_rejected(self):
        dsl = dsl_viga()
        del dsl["features"][1]["name"]
        with self.assertRaises(ValidationError):
            validate_dsl(dsl)


if __name__ == "__main__":
    unittest.main()
