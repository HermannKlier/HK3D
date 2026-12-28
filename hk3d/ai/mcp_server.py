# -*- coding: utf-8 -*-
"""Servidor MCP propio de HK3D (M7 — S1).

Habla MCP (Model Context Protocol) sobre stdio con JSON-RPC 2.0 —un mensaje
JSON por línea— sin dependencias externas (solo stdlib). Expone exactamente las
6 herramientas del hito, que delegan al núcleo:

- `create_document`: crea un `Document` (`hk3d.core.model`) y devuelve su `id`
  uuid4;
- `add_feature`: agrega una `Feature` del registro de `hk3d.features` (croquis +
  9 features de M3);
- `set_parameter`: define un parámetro del documento (`valor` numérico o
  expresión segura de `hk3d.core.parameters`); valida la expresión antes de
  asignarla, así que un valor inválido no deja estado;
- `recompute`: corre `hk3d.core.graph.recompute` y devuelve el reporte
  (features aplicadas, volumen/área/caja de la geometría);
- `run_fea_study`: arma y corre un `hk3d.fea.study.Study` (cargas/apoyos por
  `Ref`, material, malla, idealización) y devuelve `{u_max_mm, mises_max_mpa,
  sf, verification, ...}`;
- `export`: exporta la geometría a STEP con reimport validado
  (`hk3d.kernel.step.export_step`) o el documento a JSON `hk3d/1`
  (`hk3d.core.serialize.save`).

Transporte y estructura:

- `handle(request, state)` procesa un mensaje JSON-RPC y devuelve la respuesta
  (dict serializable a JSON) o `None` si era una notificación;
- `serve(stdin, stdout)` es el loop de líneas JSON;
- `main()` corre `serve` sobre stdin/stdout (`.venv/bin/python -m
  hk3d.ai.mcp_server`).

Códigos de error JSON-RPC: `-32601` herramienta/método desconocido, `-32602`
argumentos inválidos (con `data.field` = campo culpable) y `-32000` error del
núcleo (`BrokenReference`, `ExpressionError`, `KernelError`, ...). Ningún
handler usa red: el kernel OCCT es en proceso y gmsh/ccx se invocan por
subproceso desde la capa FEA.

Depende de: hk3d/core/{model,graph,serialize,parameters,errors}.py,
hk3d/features/*, hk3d/kernel/{occ,step}.py y hk3d/fea/study.py.
"""

import contextlib
import json
import math
import os
import sys
import uuid

from .. import __version__
from ..core.errors import Hk3dError
from ..core.parameters import evaluate
from ..core.serialize import save as _save_document

__all__ = [
    "PROTOCOL_VERSION",
    "SERVER_INFO",
    "TOOLS",
    "TOOL_HANDLERS",
    "ValidationError",
    "handle",
    "list_tools",
    "main",
    "new_state",
    "serve",
    "tool_add_feature",
    "tool_create_document",
    "tool_export",
    "tool_recompute",
    "tool_run_fea_study",
    "tool_set_parameter",
]

#: Versión del protocolo MCP que anuncia el servidor.
PROTOCOL_VERSION = "2024-11-05"

#: Identidad del servidor en `initialize.serverInfo`.
SERVER_INFO = {"name": "hk3d-mcp", "version": __version__}

#: Formatos de exportación soportados por la herramienta `export`.
EXPORT_FORMATS = ("step", "json")

#: Idealizaciones aceptadas por `run_fea_study` (ver hk3d/fea/study.py).
IDEALIZATIONS = ("auto", "solid", "beam")


# --------------------------------------------------------------- errores ----


class ValidationError(Hk3dError):
    """Argumento inválido de una herramienta: nombra el campo culpable."""

    def __init__(self, field, message):
        self.field = str(field)
        super().__init__("campo inválido '%s': %s" % (self.field, message))


# --------------------------------------------------------------- estado -----


def new_state(kernel_factory=None, workdir=None):
    """Estado del servidor: documentos en memoria y kernel OCCT (perezoso).

    `kernel_factory` permite inyectar otro backend (protocolo
    hk3d/kernel/backend.py); por defecto se crea `OccBackend` la primera vez que
    una herramienta necesita geometría.
    """
    return {
        "documents": {},
        "studies": {},
        "kernel": None,
        "kernel_factory": kernel_factory,
        "workdir": workdir,
    }


def _kernel(state):
    """Kernel del estado (se crea perezosamente la primera vez)."""
    kernel = state.get("kernel")
    if kernel is None:
        if state.get("kernel_factory") is not None:
            kernel = state["kernel_factory"]()
        else:
            from ..kernel.occ import OccBackend

            kernel = OccBackend()
        state["kernel"] = kernel
    return kernel


def _jsonable(value):
    """Convierte `value` en algo estrictamente serializable a JSON."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return dict((str(key), _jsonable(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_jsonable(item) for item in sorted(value, key=str)]
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _jsonable(item())
        except Exception:
            pass
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        try:
            return _jsonable(tolist())
        except Exception:
            pass
    return str(value)


# ---------------------------------------------------------- validaciones ----


def _arguments(args):
    """Valida que `args` sea un objeto JSON (dict)."""
    if args is None:
        return {}
    if not isinstance(args, dict):
        raise ValidationError("arguments", "se esperaba un objeto JSON")
    return args


def _require_document(state, args):
    """Documento referenciado por `args["id"]` (ValidationError si falta o no existe)."""
    doc_id = args.get("id")
    if not isinstance(doc_id, str) or not doc_id:
        raise ValidationError("id", "falta el uuid del documento ('id')")
    doc = state["documents"].get(doc_id)
    if doc is None:
        raise ValidationError("id", "documento inexistente: %s" % doc_id)
    return doc


def _require_str(args, field, default=None):
    """Campo de texto obligatorio (o `default` si falta)."""
    value = args.get(field)
    if value is None:
        if default is not None:
            return default
        raise ValidationError(field, "falta el campo obligatorio '%s'" % field)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(field, "se esperaba texto no vacío, no %r" % (value,))
    return value


def _require_dict(args, field, default=None):
    """Campo objeto JSON (dict) obligatorio (o `default` si falta)."""
    value = args.get(field)
    if value is None:
        if default is not None:
            return default
        raise ValidationError(field, "falta el campo obligatorio '%s'" % field)
    if not isinstance(value, dict):
        raise ValidationError(field, "se esperaba un objeto JSON, no %r" % (value,))
    return value


def _require_number(args, field, default=None):
    """Campo numérico (o `default` si falta)."""
    value = args.get(field)
    if value is None:
        if default is not None:
            return float(default)
        raise ValidationError(field, "falta el campo obligatorio '%s'" % field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(field, "se esperaba un número, no %r" % (value,))
    if not math.isfinite(float(value)):
        raise ValidationError(field, "se esperaba un número finito, no %r" % (value,))
    return float(value)


def _require_list(args, field, default=None):
    """Campo lista obligatorio (o `default` si falta)."""
    value = args.get(field)
    if value is None:
        if default is not None:
            return list(default)
        raise ValidationError(field, "falta el campo obligatorio '%s'" % field)
    if not isinstance(value, list):
        raise ValidationError(field, "se esperaba una lista JSON, no %r" % (value,))
    return value


def _ref_from_dict(data, field):
    """`Ref` de hk3d.core.topo_id a partir de `{"feature_id", "topo_id", "kind"}`."""
    from ..core.topo_id import Ref

    if not isinstance(data, dict):
        raise ValidationError(field, "se esperaba un objeto de referencia, no %r" % (data,))
    feature_id = data.get("feature_id")
    topo_id = data.get("topo_id")
    kind = data.get("kind", "face")
    if not isinstance(feature_id, str) or not feature_id:
        raise ValidationError(field, "la referencia debe traer 'feature_id'")
    if not isinstance(topo_id, str) or not topo_id:
        raise ValidationError(field, "la referencia debe traer 'topo_id'")
    if not isinstance(kind, str) or not kind:
        raise ValidationError(field, "la referencia trae 'kind' inválido: %r" % (kind,))
    return Ref(feature_id, topo_id, kind)


def _parameter_value(name, value):
    """Valida un parámetro del documento (número finito o expresión `str`)."""
    if isinstance(value, bool) or value is None:
        raise ValidationError(name, "parámetro %r inválido: %r (número o expresión)" % (name, value))
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise ValidationError(name, "parámetro %r inválido: no es finito (%r)" % (name, value))
        return float(value)
    if isinstance(value, str):
        if not value.strip():
            raise ValidationError(name, "parámetro %r inválido: expresión vacía" % (name,))
        return value
    raise ValidationError(name, "parámetro %r inválido: se esperaba número o expresión, no %r" % (name, value))


# ---------------------------------------------------------- herramientas ----


def tool_create_document(args, state):
    """`create_document` (S1): crea el documento y devuelve `{id, name, parameters, ...}`."""
    from ..core.model import Document

    args = _arguments(args)
    name = args.get("name", "documento")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("name", "se esperaba texto no vacío, no %r" % (name,))
    raw = _require_dict(args, "parameters", default={})
    parameters = {}
    for key in raw:
        if not isinstance(key, str) or not key.strip():
            raise ValidationError("parameters", "nombre de parámetro inválido: %r" % (key,))
        parameters[key] = _parameter_value("parameters.%s" % key, raw[key])
    doc = Document(name=name, parameters=parameters)
    state["documents"][doc.id] = doc
    return {
        "id": doc.id,
        "name": doc.name,
        "parameters": _jsonable(doc.parameters),
        "version": doc.version,
        "features": [],
    }


def _feature_impls():
    """Implementaciones registradas (importa el paquete de features de M3)."""
    from .. import features  # noqa: F401  (registra croquis y las 9 features)
    from ..core.graph import registered_impls

    return registered_impls()


def tool_add_feature(args, state):
    """`add_feature` (S1): agrega una feature del registro y devuelve su `id`."""
    from ..core.model import Feature

    args = _arguments(args)
    doc = _require_document(state, args)
    ftype = _require_str(args, "type")
    impls = _feature_impls()
    if ftype not in impls:
        raise ValidationError(
            "type",
            "tipo de feature desconocido %r (disponibles: %s)"
            % (ftype, ", ".join(sorted(impls))),
        )
    params = _require_dict(args, "params", default={})
    name = args.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise ValidationError("name", "se esperaba texto no vacío, no %r" % (name,))
    inputs = _require_list(args, "inputs", default=[])
    entradas = []
    for index, item in enumerate(inputs):
        campo = "inputs[%d]" % index
        ref = _ref_from_dict(item, campo)
        if ref.feature_id not in doc.features:
            raise ValidationError(
                campo, "la feature referenciada no existe en el documento: %s" % ref.feature_id
            )
        entradas.append(
            {"feature_id": ref.feature_id, "topo_id": ref.topo_id, "kind": ref.kind}
        )
    feature = Feature.from_dict(
        {
            "id": str(uuid.uuid4()),
            "type": ftype,
            "name": name or ftype,
            "params": dict(params),
            "inputs": entradas,
        }
    )
    doc.add_feature(feature)
    doc.version = int(doc.version) + 1
    return {
        "id": feature.id,
        "doc_id": doc.id,
        "type": feature.type,
        "name": feature.name,
        "params": _jsonable(feature.params),
        "inputs": _jsonable(entradas),
        "version": doc.version,
    }


def tool_set_parameter(args, state):
    """`set_parameter` (S1): asigna un parámetro del documento sin dejar estado si falla."""
    args = _arguments(args)
    doc = _require_document(state, args)
    name = _require_str(args, "name")
    if "value" not in args:
        raise ValidationError("value", "falta el campo obligatorio 'value'")
    value = _parameter_value("value", args.get("value"))
    # Valida la expresión contra los parámetros resultantes ANTES de asignarla:
    # una expresión inválida no deja el documento a medio modificar.
    candidatos = dict(doc.parameters)
    candidatos[name] = value
    try:
        evaluate(candidatos[name], candidatos)
    except Hk3dError as exc:
        raise ValidationError("value", "%s" % (exc,))
    doc.parameters[name] = value
    doc.version = int(doc.version) + 1
    resolved = {}
    for key in candidatos:
        try:
            resolved[key] = evaluate(candidatos[key], candidatos)
        except Hk3dError:
            resolved[key] = None
    return {
        "id": doc.id,
        "name": name,
        "value": _jsonable(value),
        "parameters": _jsonable(doc.parameters),
        "evaluated": _jsonable(resolved),
        "version": doc.version,
    }


def _feature_report(doc, kernel, report):
    """Resumen JSON de un `RecomputeReport`: metadatos y medidas por feature."""
    features = []
    for fid in report:
        result = report[fid]
        shape = getattr(result, "shape", None)
        item = {
            "id": fid,
            "type": result.type,
            "feature_id": result.feature_id,
            "has_shape": shape is not None,
            "meta": _jsonable(getattr(result, "meta", None) or {}),
        }
        geometry = shape is not None and not isinstance(shape, (list, tuple, dict))
        if geometry:
            item["volume_mm3"] = float(kernel.volume(shape))
            item["area_mm2"] = float(kernel.area(shape))
            item["bbox"] = _jsonable(list(kernel.bounding_box(shape)))
        features.append(item)
    return features


def tool_recompute(args, state):
    """`recompute` (S1): corre el grafo de features y devuelve el reporte."""
    from ..core.graph import recompute

    args = _arguments(args)
    doc = _require_document(state, args)
    _feature_impls()
    kernel = _kernel(state)
    report = recompute(doc, kernel)
    return {
        "id": doc.id,
        "version": doc.version,
        "applied": _jsonable(list(report.applied)),
        "skipped": _jsonable(list(report.skipped)),
        "broken_refs": _jsonable(list(report.broken_refs)),
        "features": _feature_report(doc, kernel, report),
    }


def _study_loads(args):
    """Cargas del estudio: `[{type, ref, value, dir?}]`."""
    from ..core.topo_id import Ref

    cargas = []
    for index, item in enumerate(_require_list(args, "loads", default=[])):
        campo = "loads[%d]" % index
        if not isinstance(item, dict):
            raise ValidationError(campo, "se esperaba un objeto de carga, no %r" % (item,))
        ref = _ref_from_dict(item.get("ref"), campo + ".ref")
        valor = item.get("value")
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            raise ValidationError(campo + ".value", "se esperaba un número (N), no %r" % (valor,))
        direccion = item.get("dir", [0.0, -1.0, 0.0])
        if not isinstance(direccion, (list, tuple)) or len(direccion) != 3:
            raise ValidationError(campo + ".dir", "se esperaba [x, y, z], no %r" % (direccion,))
        for componente in direccion:
            if isinstance(componente, bool) or not isinstance(componente, (int, float)):
                raise ValidationError(
                    campo + ".dir", "componente no numérica: %r" % (componente,)
                )
        carga = dict(item)
        carga["ref"] = Ref(ref.feature_id, ref.topo_id, ref.kind)
        carga["value"] = float(valor)
        carga["dir"] = [float(c) for c in direccion]
        carga.setdefault("type", "force")
        cargas.append(carga)
    return cargas


def _study_supports(args):
    """Apoyos del estudio: `[{ref, dofs}]`."""
    from ..core.topo_id import Ref

    apoyos = []
    for index, item in enumerate(_require_list(args, "supports", default=[])):
        campo = "supports[%d]" % index
        if not isinstance(item, dict):
            raise ValidationError(campo, "se esperaba un objeto de apoyo, no %r" % (item,))
        ref = _ref_from_dict(item.get("ref"), campo + ".ref")
        dofs = item.get("dofs", [1, 2, 3])
        if not isinstance(dofs, (list, tuple)) or not dofs:
            raise ValidationError(campo + ".dofs", "se esperaba una lista de grados, no %r" % (dofs,))
        for dof in dofs:
            if isinstance(dof, bool) or not isinstance(dof, int):
                raise ValidationError(campo + ".dofs", "grado no entero: %r" % (dof,))
        apoyo = dict(item)
        apoyo["ref"] = Ref(ref.feature_id, ref.topo_id, ref.kind)
        apoyo["dofs"] = [int(d) for d in dofs]
        apoyos.append(apoyo)
    return apoyos


def tool_run_fea_study(args, state):
    """`run_fea_study` (S1): arma el `Study` de FEA, lo corre y devuelve el resultado."""
    from ..fea.study import Study
    from ..pipeline import MATERIALES

    args = _arguments(args)
    doc = _require_document(state, args)
    cargas = _study_loads(args)
    if not cargas:
        raise ValidationError("loads", "el estudio necesita al menos una carga")
    apoyos = _study_supports(args)
    if not apoyos:
        raise ValidationError("supports", "el estudio necesita al menos un apoyo")
    material = _require_str(args, "material", default="A36")
    if material not in MATERIALES:
        raise ValidationError(
            "material",
            "material desconocido %r (disponibles: %s)"
            % (material, ", ".join(sorted(MATERIALES))),
        )
    idealizacion = _require_str(args, "idealization", default="auto")
    if idealizacion not in IDEALIZATIONS:
        raise ValidationError(
            "idealization",
            "idealización inválida %r (use %s)" % (idealizacion, ", ".join(IDEALIZATIONS)),
        )
    mesh_size = args.get("mesh_size")
    if mesh_size is not None:
        mesh_size = _require_number(args, "mesh_size")
    feature_ids = _require_list(args, "feature_ids", default=[])
    for index, fid in enumerate(feature_ids):
        if not isinstance(fid, str) or fid not in doc.features:
            raise ValidationError(
                "feature_ids", "el índice %d no es una feature del documento: %r" % (index, fid)
            )
    _feature_impls()
    kernel = _kernel(state)
    estudio = Study(
        name=args.get("name") if isinstance(args.get("name"), str) else "estudio",
        doc=doc,
        kernel=kernel,
        feature_ids=list(feature_ids),
        loads=cargas,
        supports=apoyos,
        material=material,
        mesh_size=mesh_size,
        idealization=idealizacion,
        workdir=state.get("workdir"),
    )
    resultado = estudio.run()
    state["studies"][estudio.id or doc.id] = estudio
    payload = _jsonable(resultado)
    payload["doc_id"] = doc.id
    return payload


def _last_geometry(doc, kernel):
    """Última forma geométrica del documento recomputado (o None)."""
    from ..core.graph import recompute

    report = recompute(doc, kernel)
    for fid in reversed(list(report)):
        shape = report[fid].shape
        if shape is not None and not isinstance(shape, (list, tuple, dict)):
            return shape, fid
    return None, None


def tool_export(args, state):
    """`export` (S1): exporta la geometría a STEP (con reimport) o el documento a JSON."""
    from ..kernel.step import export_step

    args = _arguments(args)
    doc = _require_document(state, args)
    path = _require_str(args, "path")
    fmt = _require_str(args, "format", default="step").strip().lower()
    if fmt not in EXPORT_FORMATS:
        raise ValidationError(
            "format", "formato inválido %r (use %s)" % (fmt, ", ".join(EXPORT_FORMATS))
        )
    if fmt == "json":
        _save_document(doc, path)
        return {
            "id": doc.id,
            "format": "json",
            "path": path,
            "bytes": os.path.getsize(path),
            "features": len(doc.features),
        }
    _feature_impls()
    kernel = _kernel(state)
    shape, fid = _last_geometry(doc, kernel)
    if shape is None:
        raise ValidationError("id", "el documento %s no tiene geometría para exportar" % doc.id)
    export_step(shape, path, kernel=kernel)
    return {
        "id": doc.id,
        "format": "step",
        "path": path,
        "bytes": os.path.getsize(path),
        "feature_id": fid,
        "volume_mm3": float(kernel.volume(shape)),
        "round_trip": True,
    }


#: Mapa nombre de herramienta -> handler `f(args, state) -> dict`.
TOOL_HANDLERS = {
    "create_document": tool_create_document,
    "add_feature": tool_add_feature,
    "set_parameter": tool_set_parameter,
    "recompute": tool_recompute,
    "run_fea_study": tool_run_fea_study,
    "export": tool_export,
}

_REF_SCHEMA = {
    "type": "object",
    "properties": {
        "feature_id": {"type": "string", "description": "uuid de la feature referenciada"},
        "topo_id": {"type": "string", "description": "TopoId de la sub-forma (o 'body'/'profile')"},
        "kind": {"type": "string", "enum": ["face", "edge", "vertex"], "default": "face"},
    },
    "required": ["feature_id", "topo_id"],
}

#: Definiciones de las 6 herramientas (nombre, descripción y `inputSchema` JSON).
TOOLS = [
    {
        "name": "create_document",
        "description": "Crea un documento HK3D vacío y devuelve su id uuid4.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "nombre del documento"},
                "parameters": {
                    "type": "object",
                    "description": "parámetros del documento (mm/deg/N/MPa): número o expresión",
                    "additionalProperties": {"type": ["number", "string"]},
                },
            },
        },
    },
    {
        "name": "add_feature",
        "description": "Agrega una feature del registro de HK3D (sketch, extrude, revolve, fillet, shell, chamfer, boolean, hole, pattern, mirror).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "uuid del documento"},
                "type": {"type": "string", "description": "tipo de feature registrado"},
                "name": {"type": "string", "description": "nombre legible de la feature"},
                "params": {"type": "object", "description": "parámetros de la feature (incluye expresiones)"},
                "inputs": {
                    "type": "array",
                    "description": "referencias a features previas",
                    "items": _REF_SCHEMA,
                },
            },
            "required": ["id", "type"],
        },
    },
    {
        "name": "set_parameter",
        "description": "Asigna un parámetro del documento (número o expresión segura) y devuelve los parámetros.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "uuid del documento"},
                "name": {"type": "string", "description": "nombre del parámetro"},
                "value": {
                    "type": ["number", "string"],
                    "description": "valor numérico o expresión (p. ej. 'L/2')",
                },
            },
            "required": ["id", "name", "value"],
        },
    },
    {
        "name": "recompute",
        "description": "Recomputa el grafo de features del documento y devuelve el reporte con medidas.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "uuid del documento"}},
            "required": ["id"],
        },
    },
    {
        "name": "run_fea_study",
        "description": "Arma y corre un Study de FEA estático lineal (cargas y apoyos por Ref) y devuelve u_max_mm, mises_max_mpa, sf y verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "uuid del documento"},
                "name": {"type": "string", "description": "nombre del estudio"},
                "feature_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "features que aportan geometría (por defecto todas)",
                },
                "loads": {
                    "type": "array",
                    "description": "cargas: [{type, ref, value, dir}]",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "default": "force"},
                            "ref": _REF_SCHEMA,
                            "value": {"type": "number", "description": "magnitud en N"},
                            "dir": {
                                "type": "array",
                                "items": {"type": "number"},
                                "description": "dirección [x, y, z]",
                            },
                        },
                        "required": ["ref", "value"],
                    },
                },
                "supports": {
                    "type": "array",
                    "description": "apoyos: [{ref, dofs}]",
                    "items": {
                        "type": "object",
                        "properties": {
                            "ref": _REF_SCHEMA,
                            "dofs": {"type": "array", "items": {"type": "integer"}},
                        },
                        "required": ["ref"],
                    },
                },
                "material": {"type": "string", "default": "A36"},
                "mesh_size": {"type": "number", "description": "tamaño global de malla (mm)"},
                "idealization": {"type": "string", "enum": list(IDEALIZATIONS), "default": "auto"},
            },
            "required": ["id", "loads", "supports"],
        },
    },
    {
        "name": "export",
        "description": "Exporta la geometría del documento a STEP (con reimport validado) o el documento a JSON hk3d/1.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "uuid del documento"},
                "path": {"type": "string", "description": "ruta del archivo de salida"},
                "format": {"type": "string", "enum": list(EXPORT_FORMATS), "default": "step"},
            },
            "required": ["id", "path"],
        },
    },
]


def list_tools():
    """Definiciones de las 6 herramientas MCP (copia defensiva)."""
    return json.loads(json.dumps(TOOLS))


# ---------------------------------------------------------- transporte ------


@contextlib.contextmanager
def _clean_stdout():
    """Desvía a stderr el ruido nativo (OCCT) que los handlers escriben en fd 1.

    El canal MCP es stdout línea por línea: si la librería nativa (OCCT al
    exportar STEP) vuelca su salida en fd 1, el cliente recibe una línea que no
    es JSON. Durante el handler fd 1 apunta a fd 2 y se restaura al terminar.
    """
    saved = None
    try:
        sys.stdout.flush()
        saved = os.dup(1)
        os.dup2(2, 1)
    except Exception:
        if saved is not None:
            try:
                os.dup2(saved, 1)
            finally:
                os.close(saved)
        saved = None
        yield
        return
    try:
        yield
    finally:
        try:
            sys.stdout.flush()
            os.dup2(saved, 1)
        finally:
            os.close(saved)


def _ok(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id, code, message, data=None):
    payload = {"code": int(code), "message": str(message)}
    if data is not None:
        payload["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": payload}


def _tool_response(payload):
    """Respuesta MCP `tools/call`: contenido de texto + `structuredContent`."""
    payload = _jsonable(payload)
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "structuredContent": payload,
        "isError": False,
    }


def handle(request, state):
    """Procesa un mensaje JSON-RPC 2.0 y devuelve la respuesta (o None si es notificación)."""
    if not isinstance(request, dict):
        return _error(None, -32600, "solicitud inválida: se esperaba un objeto JSON-RPC")
    msg_id = request.get("id")
    notification = "id" not in request
    if request.get("jsonrpc") != "2.0":
        return None if notification else _error(msg_id, -32600, "solicitud inválida: falta jsonrpc '2.0'")
    method = request.get("method")
    if not isinstance(method, str) or not method:
        return None if notification else _error(msg_id, -32600, "solicitud inválida: falta 'method'")
    params = request.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return None if notification else _error(
            msg_id, -32602, "campo inválido 'params': se esperaba un objeto JSON"
        )

    if method == "initialize":
        result = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": dict(SERVER_INFO),
        }
        return None if notification else _ok(msg_id, result)

    if method in ("notifications/initialized", "initialized"):
        return None

    if method == "ping":
        return None if notification else _ok(msg_id, {})

    if method == "tools/list":
        return None if notification else _ok(msg_id, {"tools": list_tools()})

    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return None if notification else _error(
                msg_id,
                -32602,
                "campo inválido 'name': se esperaba el nombre de la herramienta",
                {"field": "name"},
            )
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            return None if notification else _error(
                msg_id, -32601, "herramienta desconocida: '%s'" % name
            )
        arguments = params.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            return None if notification else _error(
                msg_id,
                -32602,
                "campo inválido 'arguments': se esperaba un objeto JSON",
                {"field": "arguments"},
            )
        try:
            with _clean_stdout():
                payload = handler(arguments or {}, state)
        except ValidationError as exc:
            return None if notification else _error(
                msg_id, -32602, str(exc), {"field": exc.field}
            )
        except Hk3dError as exc:
            return None if notification else _error(
                msg_id, -32000, "%s: %s" % (type(exc).__name__, exc)
            )
        except Exception as exc:  # el loop no debe caerse por un handler
            return None if notification else _error(
                msg_id, -32000, "error interno: %s: %s" % (type(exc).__name__, exc)
            )
        return None if notification else _ok(msg_id, _tool_response(payload))

    return None if notification else _error(msg_id, -32601, "método desconocido: '%s'" % method)


def serve(stdin, stdout, state=None):
    """Loop MCP sobre stdio: una línea JSON por mensaje, una respuesta por línea."""
    state = state if state is not None else new_state()
    for line in stdin:
        text = line.strip()
        if not text:
            continue
        try:
            request = json.loads(text)
        except ValueError as exc:
            respuesta = _error(None, -32700, "JSON inválido: %s" % (exc,))
        else:
            respuesta = handle(request, state)
        if respuesta is None:
            continue
        stdout.write(json.dumps(_jsonable(respuesta), ensure_ascii=False) + "\n")
        stdout.flush()


def main(argv=None):
    """Entrada del servidor MCP (`.venv/bin/python -m hk3d.ai.mcp_server`).

    El canal del protocolo se guarda en un duplicado del fd 1 y el fd 1 original
    se apunta a stderr: así el ruido nativo de OCCT/ccx (que escribe en fd 1 con
    su propio buffer) nunca cae en la línea JSON que espera el cliente.
    """
    try:
        protocolo = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)
    except OSError:
        serve(sys.stdin, sys.stdout)
        return 0
    try:
        serve(sys.stdin, protocolo)
    finally:
        protocolo.flush()
        protocolo.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
