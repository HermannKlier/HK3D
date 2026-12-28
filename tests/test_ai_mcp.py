# -*- coding: utf-8 -*-
"""Tests de S1 (M7): servidor MCP propio de HK3D sobre stdio (JSON-RPC 2.0).

Cubre el criterio observable de S1:

- `.venv/bin/python -m hk3d.ai.mcp_server` responde `initialize` con la lista de
  capacidades (protocolVersion, capabilities, serverInfo);
- `tools/list` devuelve exactamente las 6 herramientas con su `inputSchema`;
- `tools/call` de `create_document` devuelve un `id` uuid4 que
  `add_feature`/`set_parameter`/`recompute`/`export` aceptan;
- `run_fea_study` delega en `hk3d.fea.study.Study`;
- herramienta desconocida -> error JSON-RPC -32601; argumentos inválidos ->
  error de validación (-32602) con el campo culpable y sin crear estado;
- cada respuesta es serializable a JSON y ningún handler usa red.

Cliente real: un subproceso (`McpClient`). Los casos de validación se prueban
además en proceso con `handle()`.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples.viga_parametrica import beam_sketch  # noqa: E402
from tests._fea_common import CENTRO_APOYO, CENTRO_CARGA, ref_cara  # noqa: E402

SERVER_MODULE = "hk3d.ai.mcp_server"
TOOLS_ESPERADAS = [
    "add_feature",
    "create_document",
    "export",
    "recompute",
    "run_fea_study",
    "set_parameter",
]


# --------------------------------------------------------------- cliente ----


class McpClient(object):
    """Cliente MCP mínimo: JSON-RPC 2.0 por líneas sobre stdin/stdout del subproceso."""

    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", SERVER_MODULE],
            cwd=PROJECT_ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._next_id = 0

    def send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def read(self):
        line = self.proc.stdout.readline()
        if not line:
            raise AssertionError("el servidor cerró stdout: %s" % self.proc.stderr.read())
        return json.loads(line)

    def request(self, method, params=None):
        self._next_id += 1
        message = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        respuesta = self.read()
        assert respuesta.get("id") == self._next_id, respuesta
        return respuesta

    def call(self, name, arguments=None):
        params = {"name": name}
        if arguments is not None:
            params["arguments"] = arguments
        return self.request("tools/call", params)

    def call_ok(self, name, arguments=None):
        respuesta = self.call(name, arguments)
        assert "result" in respuesta, respuesta
        resultado = respuesta["result"]
        payload = resultado.get("structuredContent")
        assert isinstance(payload, dict), resultado
        # El texto que viaja en `content` es el mismo payload en JSON.
        assert json.loads(resultado["content"][0]["text"]) == payload
        return payload

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        self.proc.wait(timeout=60)
        self.stderr_text = self.proc.stderr.read()
        self.proc.stdout.close()
        self.proc.stderr.close()


class McpServidorSubprocesoTest(unittest.TestCase):
    """S1 — el servidor corre como subproceso y habla MCP (JSON-RPC 2.0) por stdio."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="hk3d-mcp-")
        cls.client = McpClient()

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_initialize_reports_capabilities(self):
        respuesta = self.client.request(
            "initialize",
            {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
        )
        self.assertIn("result", respuesta, respuesta)
        resultado = respuesta["result"]
        self.assertIsInstance(resultado["protocolVersion"], str)
        self.assertTrue(resultado["protocolVersion"])
        self.assertIn("tools", resultado["capabilities"])
        self.assertIsInstance(resultado["serverInfo"]["name"], str)
        self.assertIsInstance(resultado["serverInfo"]["version"], str)
        json.dumps(respuesta)

    def test_tools_list_has_exactly_the_six_tools_with_input_schema(self):
        respuesta = self.client.request("tools/list")
        self.assertIn("result", respuesta, respuesta)
        herramientas = respuesta["result"]["tools"]
        nombres = sorted(h["name"] for h in herramientas)
        self.assertEqual(nombres, TOOLS_ESPERADAS)
        for herramienta in herramientas:
            esquema = herramienta["inputSchema"]
            self.assertEqual(esquema["type"], "object", herramienta)
            self.assertIsInstance(esquema["properties"], dict, herramienta)
            self.assertIsInstance(herramienta.get("description"), str)
        json.dumps(respuesta)

    def test_create_document_returns_a_uuid4_and_the_flow_accepts_it(self):
        doc = self.client.call_ok("create_document", {"name": "viga M7", "parameters": {"L": 254.0, "B": 25.4, "H": 25.4}})
        doc_id = doc["id"]
        self.assertEqual(uuid.UUID(doc_id).version, 4)
        self.assertEqual(doc["name"], "viga M7")

        croquis = self.client.call_ok(
            "add_feature", {"id": doc_id, "type": "sketch", "params": beam_sketch()}
        )
        self.assertEqual(uuid.UUID(croquis["id"]).version, 4)
        self.assertEqual(croquis["type"], "sketch")

        viga = self.client.call_ok(
            "add_feature",
            {
                "id": doc_id,
                "type": "extrude",
                "name": "Viga 254 mm",
                "params": {"depth": "L"},
                "inputs": [
                    {"feature_id": croquis["id"], "topo_id": "profile", "kind": "face"}
                ],
            },
        )
        self.assertEqual(viga["type"], "extrude")

        reporte = self.client.call_ok("recompute", {"id": doc_id})
        self.assertEqual(sorted(reporte["applied"]), sorted([croquis["id"], viga["id"]]))
        volumen = {f["id"]: f.get("volume_mm3") for f in reporte["features"]}
        self.assertAlmostEqual(volumen[viga["id"]], 254.0 * 25.4 * 25.4, delta=0.2)

        cambiado = self.client.call_ok("set_parameter", {"id": doc_id, "name": "L", "value": 300.0})
        self.assertEqual(cambiado["parameters"]["L"], 300.0)
        reporte = self.client.call_ok("recompute", {"id": doc_id})
        volumen = {f["id"]: f.get("volume_mm3") for f in reporte["features"]}
        self.assertAlmostEqual(volumen[viga["id"]], 300.0 * 25.4 * 25.4, delta=0.2)

        destino = os.path.join(self.tmp, "viga_mcp.step")
        exportado = self.client.call_ok("export", {"id": doc_id, "path": destino})
        self.assertTrue(os.path.exists(destino), exportado)
        self.assertGreater(os.path.getsize(destino), 0)
        self.assertAlmostEqual(exportado["volume_mm3"], 300.0 * 25.4 * 25.4, delta=0.2)

        # El canal stdio sigue siendo JSON puro después del export STEP (el ruido
        # nativo de OCCT va a stderr, no a stdout).
        self.assertEqual(len(self.client.request("tools/list")["result"]["tools"]), 6)

    def test_unknown_tool_returns_32601(self):
        respuesta = self.client.call("herramienta_fantasma", {"id": "x"})
        self.assertNotIn("result", respuesta, respuesta)
        self.assertEqual(respuesta["error"]["code"], -32601)
        self.assertIn("herramienta_fantasma", respuesta["error"]["message"])
        json.dumps(respuesta)

    def test_unknown_method_returns_32601(self):
        respuesta = self.client.request("resources/list")
        self.assertEqual(respuesta["error"]["code"], -32601, respuesta)


class McpValidacionTest(unittest.TestCase):
    """S1 — argumentos inválidos: error con el campo culpable y sin crear estado."""

    def setUp(self):
        from hk3d.ai import mcp_server

        self.modulo = mcp_server
        self.state = mcp_server.new_state()

    def _error_de_llamada(self, nombre, argumentos):
        respuesta = self.modulo.handle(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": nombre, "arguments": argumentos},
            },
            self.state,
        )
        self.assertNotIn("result", respuesta, respuesta)
        self.assertEqual(respuesta["error"]["code"], -32602, respuesta)
        json.dumps(respuesta)
        return respuesta["error"]

    def test_create_document_with_invalid_parameters_names_the_field(self):
        error = self._error_de_llamada("create_document", {"parameters": ["L", 300]})
        self.assertIn("parameters", error["message"])
        self.assertEqual(error["data"]["field"], "parameters")
        self.assertEqual(self.state["documents"], {})

    def test_add_feature_without_type_names_type(self):
        doc = self.modulo.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "create_document", "arguments": {}}},
            self.state,
        )["result"]["structuredContent"]
        error = self._error_de_llamada("add_feature", {"id": doc["id"]})
        self.assertIn("type", error["message"])
        self.assertEqual(error["data"]["field"], "type")
        self.assertEqual(self._documento(doc["id"]).features, {})

    def test_add_feature_with_unknown_type_names_type_and_creates_nothing(self):
        doc = self._nuevo_documento()
        error = self._error_de_llamada(
            "add_feature", {"id": doc["id"], "type": "malla", "params": {"verts": []}}
        )
        self.assertIn("malla", error["message"])
        self.assertEqual(error["data"]["field"], "type")
        self.assertEqual(self._documento(doc["id"]).features, {})

    def test_add_feature_with_unknown_document_names_id(self):
        error = self._error_de_llamada("add_feature", {"id": "no-existe", "type": "extrude"})
        self.assertEqual(error["data"]["field"], "id")
        self.assertEqual(self.state["documents"], {})

    def test_set_parameter_without_name_names_name(self):
        doc = self._nuevo_documento()
        error = self._error_de_llamada("set_parameter", {"id": doc["id"], "value": 3.0})
        self.assertEqual(error["data"]["field"], "name")
        self.assertEqual(self._documento(doc["id"]).parameters, {})

    def test_set_parameter_with_unsafe_expression_names_value_and_keeps_state(self):
        doc = self._nuevo_documento({"L": 254.0})
        error = self._error_de_llamada(
            "set_parameter", {"id": doc["id"], "name": "L", "value": "__import__('os')"}
        )
        self.assertEqual(error["data"]["field"], "value")
        self.assertIn("value", error["message"])
        self.assertEqual(self._documento(doc["id"]).parameters, {"L": 254.0})

    def test_recompute_without_id_names_id(self):
        error = self._error_de_llamada("recompute", {})
        self.assertEqual(error["data"]["field"], "id")
        self.assertEqual(self.state["documents"], {})

    def test_run_fea_study_with_invalid_loads_names_loads(self):
        doc = self._nuevo_documento()
        error = self._error_de_llamada(
            "run_fea_study", {"id": doc["id"], "loads": "1000 N", "supports": []}
        )
        self.assertEqual(error["data"]["field"], "loads")

    def test_run_fea_study_with_unknown_material_names_material(self):
        doc = self._nuevo_documento()
        cargas = [{"type": "force", "ref": {"feature_id": "f", "topo_id": "t"}, "value": 1.0}]
        apoyos = [{"ref": {"feature_id": "f", "topo_id": "t"}, "dofs": [1, 2, 3]}]
        error = self._error_de_llamada(
            "run_fea_study",
            {"id": doc["id"], "loads": cargas, "supports": apoyos, "material": "UNOBTAINIUM"},
        )
        self.assertEqual(error["data"]["field"], "material")

    def test_export_without_path_names_path(self):
        doc = self._nuevo_documento()
        error = self._error_de_llamada("export", {"id": doc["id"]})
        self.assertEqual(error["data"]["field"], "path")

    def test_export_with_unknown_format_names_format(self):
        doc = self._nuevo_documento()
        error = self._error_de_llamada(
            "export", {"id": doc["id"], "path": os.path.join(tempfile.gettempdir(), "x.bin"), "format": "obj"}
        )
        self.assertEqual(error["data"]["field"], "format")

    # ------------------------------------------------------------ helpers ---

    def _nuevo_documento(self, parametros=None):
        argumentos = {"name": "doc"}
        if parametros is not None:
            argumentos["parameters"] = dict(parametros)
        respuesta = self.modulo.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "create_document", "arguments": argumentos}},
            self.state,
        )
        return respuesta["result"]["structuredContent"]

    def _documento(self, doc_id):
        return self.state["documents"][doc_id]


class McpCanalLimpioTest(unittest.TestCase):
    """S1 — el ruido nativo del export STEP no contamina el canal stdout."""

    def test_export_step_noise_goes_to_stderr_and_stdout_stays_json(self):
        tmp = tempfile.mkdtemp(prefix="hk3d-mcp-canal-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        cliente = McpClient()
        try:
            doc = cliente.call_ok("create_document", {"parameters": {"L": 254.0, "B": 25.4, "H": 25.4}})
            croquis = cliente.call_ok("add_feature", {"id": doc["id"], "type": "sketch", "params": beam_sketch()})
            cliente.call_ok(
                "add_feature",
                {
                    "id": doc["id"],
                    "type": "extrude",
                    "params": {"depth": "L"},
                    "inputs": [{"feature_id": croquis["id"], "topo_id": "profile", "kind": "face"}],
                },
            )
            cliente.call_ok("recompute", {"id": doc["id"]})
            cliente.call_ok("export", {"id": doc["id"], "path": os.path.join(tmp, "viga.step")})
            # Si OCCT hubiera escrito en stdout, esta lectura no sería JSON.
            respuesta = cliente.request("tools/list")
            self.assertEqual(len(respuesta["result"]["tools"]), 6)
        finally:
            cliente.close()
        self.assertIn("Statistics on Transfer", cliente.stderr_text)


class McpEnProcesoTest(unittest.TestCase):
    """S1 — `handle()` en proceso: FEA, export JSON, JSON serializable y sin red."""

    def setUp(self):
        from hk3d.ai import mcp_server

        self.modulo = mcp_server
        self.tmp = tempfile.mkdtemp(prefix="hk3d-mcp-proc-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state = mcp_server.new_state(workdir=self.tmp)

    def _llamar(self, nombre, argumentos=None):
        respuesta = self.modulo.handle(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": nombre, "arguments": argumentos or {}}},
            self.state,
        )
        json.dumps(respuesta)
        return respuesta["result"]["structuredContent"]

    def _viga(self):
        doc = self._llamar("create_document", {"parameters": {"L": 254.0, "B": 25.4, "H": 25.4}})
        croquis = self._llamar("add_feature", {"id": doc["id"], "type": "sketch", "params": beam_sketch()})
        viga = self._llamar(
            "add_feature",
            {
                "id": doc["id"],
                "type": "extrude",
                "params": {"depth": "L"},
                "inputs": [{"feature_id": croquis["id"], "topo_id": "profile", "kind": "face"}],
            },
        )
        self._llamar("recompute", {"id": doc["id"]})
        return doc, viga["id"]

    def test_run_fea_study_delegates_to_the_study_and_returns_mises_and_sf(self):
        doc, fid = self._viga()
        documento = self.state["documents"][doc["id"]]
        kernel = self.state["kernel"]
        from hk3d.core.graph import recompute

        shape = recompute(documento, kernel)[fid].shape
        apoyo = ref_cara(documento, fid, shape, CENTRO_APOYO)
        carga = ref_cara(documento, fid, shape, CENTRO_CARGA)
        resultado = self._llamar(
            "run_fea_study",
            {
                "id": doc["id"],
                "loads": [
                    {
                        "type": "force",
                        "ref": {"feature_id": carga.feature_id, "topo_id": carga.topo_id, "kind": "face"},
                        "value": 1000.0,
                        "dir": [0, -1, 0],
                    }
                ],
                "supports": [
                    {"ref": {"feature_id": apoyo.feature_id, "topo_id": apoyo.topo_id, "kind": "face"},
                     "dofs": [1, 2, 3]}
                ],
                "material": "A36",
                "feature_ids": [fid],
                "idealization": "beam",
            },
        )
        self.assertLess(abs(resultado["u_max_mm"] - 0.787) / 0.787, 0.20, resultado)
        self.assertLess(abs(resultado["mises_max_mpa"] - 93.0) / 93.0, 0.20, resultado)
        self.assertAlmostEqual(resultado["sf"], 250.0 / resultado["mises_max_mpa"], places=6)
        self.assertEqual(resultado["material"], "A36")
        self.assertIn("verification", resultado)

    def test_export_json_writes_the_document(self):
        doc, _fid = self._viga()
        destino = os.path.join(self.tmp, "viga.hk3d.json")
        resultado = self._llamar("export", {"id": doc["id"], "path": destino, "format": "json"})
        self.assertTrue(os.path.exists(destino))
        self.assertEqual(resultado["format"], "json")
        with open(destino, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["format"], "hk3d/1")
        self.assertEqual(data["document"]["id"], doc["id"])

    def test_handlers_do_not_use_the_network(self):
        with mock.patch("socket.socket", side_effect=AssertionError("red prohibida")):
            with mock.patch("socket.create_connection", side_effect=AssertionError("red prohibida")):
                doc, _fid = self._viga()
                destino = os.path.join(self.tmp, "sin_red.step")
                self._llamar("export", {"id": doc["id"], "path": destino})
                self.assertTrue(os.path.exists(destino))

    def test_module_does_not_import_network_libraries(self):
        import hk3d.ai.mcp_server as modulo

        with open(modulo.__file__, encoding="utf-8") as fh:
            arbol = ast.parse(fh.read())
        importados = set()
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Import):
                for alias in nodo.names:
                    importados.add(alias.name.split(".")[0])
            elif isinstance(nodo, ast.ImportFrom) and nodo.module:
                importados.add(nodo.module.split(".")[0])
        for prohibido in ("socket", "urllib", "http", "requests", "ftplib", "smtplib"):
            self.assertNotIn(prohibido, importados)

    def test_notification_without_id_gets_no_response(self):
        respuesta = self.modulo.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, self.state)
        self.assertIsNone(respuesta)

    def test_handler_crash_returns_error_and_keeps_the_loop_alive(self):
        doc = self._llamar("create_document", {"parameters": {"L": 1.0}})

        def explota(args, state):
            raise RuntimeError("boom")

        with mock.patch.dict(self.modulo.TOOL_HANDLERS, {"export": explota}):
            respuesta = self.modulo.handle(
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                 "params": {"name": "export", "arguments": {"id": doc["id"], "path": "x.step"}}},
                self.state,
            )
        self.assertEqual(respuesta["error"]["code"], -32000, respuesta)
        self.assertIn("boom", respuesta["error"]["message"])
        # El servidor sigue respondiendo normalmente después del fallo.
        self.assertEqual(len(self._llamar("recompute", {"id": doc["id"]})["applied"]), 0)

    def test_invalid_jsonrpc_request_returns_minus_32600(self):
        respuesta = self.modulo.handle({"jsonrpc": "2.0", "id": 9}, self.state)
        self.assertEqual(respuesta["error"]["code"], -32600)

    def test_serve_reads_and_writes_one_json_line_per_message(self):
        import io

        entrada = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "create_document", "arguments": {}}}) + "\n"
        )
        salida = io.StringIO()
        self.modulo.serve(entrada, salida)
        lineas = [json.loads(linea) for linea in salida.getvalue().splitlines() if linea.strip()]
        self.assertEqual([linea["id"] for linea in lineas], [1, 2])
        self.assertEqual(len(lineas[0]["result"]["tools"]), 6)
        self.assertEqual(uuid.UUID(lineas[1]["result"]["structuredContent"]["id"]).version, 4)


if __name__ == "__main__":
    unittest.main()
