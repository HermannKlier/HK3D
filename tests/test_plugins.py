# -*- coding: utf-8 -*-
"""Tests de S5 (API de plugins) de M8."""

import os
import sys
import tempfile
import textwrap
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from hk3d.core.graph import recompute, registered_impls  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.plugins import API_VERSION, PluginError, PluginRegistry  # noqa: E402

PLUGIN_OK = '''
# -*- coding: utf-8 -*-
API_VERSION = "hk3d-plugin/1"
NAME = "test_pad"

from hk3d.core.model import Result


class TestPadImpl(object):
    type = "test_pad"

    def apply(self, ctx):
        lado = float(ctx.params.get("side", 10.0))
        return Result(
            shape=ctx.kernel.make_box(lado, lado, lado),
            feature_id=ctx.feature.id,
            type="test_pad",
        )


TYPES = {"test_pad": TestPadImpl()}
VALIDATORS = {"side": lambda v: v > 0}
'''

PLUGIN_VERSION_MALA = '''
API_VERSION = "hk3d-plugin/99"
NAME = "viejo"
TYPES = {}
'''

PLUGIN_QUE_EXPLOTA = '''
API_VERSION = "hk3d-plugin/1"
NAME = "explotador"


class _Impl(object):
    type = "boom"

    def apply(self, ctx):
        raise RuntimeError("kaboom")


TYPES = {"boom": _Impl()}
'''

PLUGIN_COLISION = '''
API_VERSION = "hk3d-plugin/1"
NAME = "copion"

from hk3d.core.model import Result


class _Impl(object):
    type = "test_pad"

    def apply(self, ctx):
        return Result(shape=None, feature_id=ctx.feature.id, type="test_pad")


TYPES = {"test_pad": _Impl()}
'''

PLUGIN_TIPO_DEL_NUCLEO = '''
API_VERSION = "hk3d-plugin/1"
NAME = "invasor"

from hk3d.features.extrude import EXTRUDE_IMPL

TYPES = {"extrude": EXTRUDE_IMPL}
'''


def _escribir(directorio, nombre, contenido):
    ruta = os.path.join(directorio, nombre)
    with open(ruta, "w", encoding="utf-8") as fh:
        fh.write(textwrap.dedent(contenido))
    return ruta


class PluginCargaTest(unittest.TestCase):
    """S5 — un plugin registra `test_pad` y el documento recomputa."""

    def setUp(self):
        self.registro = PluginRegistry()
        self.tmp = tempfile.mkdtemp(prefix="hk3d-plugins-")

    def tearDown(self):
        for nombre in list(self.registro.plugins):
            self.registro.unregister(nombre)

    def test_plugin_registers_a_feature_type_that_recomputes(self):
        _escribir(self.tmp, "pad_plugin.py", PLUGIN_OK)
        cargados = self.registro.load_directory(self.tmp)
        self.assertEqual(len(cargados), 1)
        self.assertIn("test_pad", self.registro.feature_types())

        doc = Document(name="con plugin")
        doc.add_feature(Feature(type="test_pad", name="pad", params={"side": 10.0}))
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[list(doc.features)[0]].shape
        self.assertAlmostEqual(kernel.volume(forma), 1000.0, delta=0.01)

    def test_registry_lists_active_types_and_plugins(self):
        _escribir(self.tmp, "pad_plugin.py", PLUGIN_OK)
        self.registro.load_directory(self.tmp)
        listado = self.registro.list()
        self.assertEqual(len(listado), 1)
        self.assertEqual(listado[0]["name"], "test_pad")
        self.assertEqual(listado[0]["api_version"], API_VERSION)
        self.assertEqual(listado[0]["types"], ["test_pad"])
        self.assertIn("test_pad", self.registro.feature_types())
        self.assertIsNotNone(self.registro.resolve("test_pad"))

    def test_validators_are_registered_and_run(self):
        _escribir(self.tmp, "pad_plugin.py", PLUGIN_OK)
        self.registro.load_directory(self.tmp)
        self.assertIn("side", self.registro.validators())
        doc = Document(name="val", parameters={"side": -1.0})
        errores = self.registro.validate_parameters(doc)
        self.assertTrue(errores)
        self.assertEqual(errores[0]["plugin"], "test_pad")
        doc.parameters["side"] = 2.0
        self.assertEqual(self.registro.validate_parameters(doc), [])


class PluginErroresTest(unittest.TestCase):
    """S5 — versión de API, colisión de tipos y fallo en apply."""

    def tearDown(self):
        for nombre in list(getattr(self, "registro", PluginRegistry()).plugins):
            self.registro.unregister(nombre)

    def test_wrong_api_version_names_declared_and_required(self):
        self.registro = PluginRegistry()
        tmp = tempfile.mkdtemp(prefix="hk3d-plugins-ver-")
        _escribir(tmp, "viejo.py", PLUGIN_VERSION_MALA)
        with self.assertRaises(PluginError) as cm:
            self.registro.load_directory(tmp)
        mensaje = str(cm.exception)
        self.assertIn("hk3d-plugin/99", mensaje)
        self.assertIn(API_VERSION, mensaje)

    def test_type_declared_twice_raises_naming_the_type(self):
        self.registro = PluginRegistry()
        tmp = tempfile.mkdtemp(prefix="hk3d-plugins-col-")
        _escribir(tmp, "a_pad.py", PLUGIN_OK)
        _escribir(tmp, "b_copion.py", PLUGIN_COLISION)
        with self.assertRaises(PluginError) as cm:
            self.registro.load_directory(tmp)
        self.assertIn("test_pad", str(cm.exception))

    def test_plugin_cannot_override_a_core_type(self):
        self.registro = PluginRegistry()
        tmp = tempfile.mkdtemp(prefix="hk3d-plugins-core-")
        _escribir(tmp, "invasor.py", PLUGIN_TIPO_DEL_NUCLEO)
        with self.assertRaises(PluginError) as cm:
            self.registro.load_directory(tmp)
        self.assertIn("extrude", str(cm.exception))

    def test_exception_in_apply_reports_plugin_name_and_keeps_doc(self):
        import hk3d.features  # noqa: F401 - registra los tipos del núcleo

        self.registro = PluginRegistry()
        tmp = tempfile.mkdtemp(prefix="hk3d-plugins-boom-")
        _escribir(tmp, "boom.py", PLUGIN_QUE_EXPLOTA)
        self.registro.load_directory(tmp)

        doc = Document(name="explotado")
        doc.add_feature(Feature(type="boom", name="boom", params={}))
        antes = doc.to_dict()
        with self.assertRaises(PluginError) as cm:
            recompute(doc, OccBackend())
        self.assertIn("explotador", str(cm.exception))
        self.assertIn("kaboom", str(cm.exception))
        self.assertEqual(doc.to_dict(), antes)
        self.assertIn("boom", registered_impls())


if __name__ == "__main__":
    unittest.main()
