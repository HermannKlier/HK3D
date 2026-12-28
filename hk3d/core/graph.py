# -*- coding: utf-8 -*-
"""Grafo de features (DAG): orden topológico y recompute incremental (S2).

Interfaz mínima de feature para M3 (hk3d/features/base.py la implementa):

    class FeatureImpl:
        type: str                                  # coincide con Feature.type
        def apply(self, ctx: "ApplyContext") -> Result: ...

`ApplyContext` expone:
  - `doc`: Document en recompute.
  - `feature`: Feature que se aplica.
  - `kernel`: kernel inyectado en recompute (protocolo hk3d/kernel/backend.py).
  - `params`: dict con los parámetros de la feature ya evaluados a float contra
    `doc.parameters` (números y expresiones; bool/None/dict/list pasan tal cual;
    un str que no sea expresión válida lanza ExpressionError).
  - `refs`: tupla de `Ref` declarados en `feature.inputs`.
  - `input_shapes`: dict {feature_id: shape} con el resultado de cada feature
    referenciada en `feature.inputs` (sin duplicados, en orden de inputs). La
    resolución de sub-formas por `Ref.topo_id` es de la feature (M3, con TopoId).

`recompute(doc, kernel, impls=None, cache=None, raise_broken=True)` devuelve un
`RecomputeReport` (dict `{feature_id: Result}`) con `.broken_refs`,
`.applied` y `.skipped`. Aplica en orden topológico solo las features sucias
(tipo, params evaluados, inputs o firmas de sus inputs cambiaron) y sus
dependientes aguas abajo. Los `Ref` a features inexistentes o no aplicadas se
reportan en `.broken_refs` (dicts con feature_id, topo_id, kind, reason) y la
feature se omite; con `raise_broken=True` (por defecto, S4) se lanza
`BrokenReference`; con `raise_broken=False` se colecta en `.broken_refs`. Un
`BrokenReference` lanzado por `impl.apply` (TopoId.resolve) nunca se silencia:
propaga.

Depende de: hk3d/core/model.py, hk3d/core/parameters.py y hk3d/core/errors.py.
"""

import weakref

from .errors import BrokenReference, CycleError, Hk3dError
from .model import Result
from .parameters import evaluate

# Implementaciones de feature registradas globalmente (type -> impl).
_IMPLS = {}

# Caché de resultados por documento para el recompute incremental:
# Document (identidad) -> {"kernel": kernel, "results": {feature_id: (firma, Result)}}.
_DOC_STATES = weakref.WeakKeyDictionary()


class ApplyContext(object):
    """Contexto de aplicación de una feature (ver docstring del módulo)."""

    def __init__(self, doc, feature, kernel, params, refs, input_shapes):
        self.doc = doc
        self.feature = feature
        self.kernel = kernel
        self.params = params
        self.refs = refs
        self.input_shapes = input_shapes

    def __repr__(self):
        return "ApplyContext(feature_id=%r, type=%r)" % (
            getattr(self.feature, "id", None),
            getattr(self.feature, "type", None),
        )


class RecomputeReport(dict):
    """Mapping {feature_id: Result} + metadatos de una pasada de recompute."""

    def __init__(self):
        dict.__init__(self)
        self.broken_refs = []
        self.applied = []
        self.skipped = []


def register_impl(impl):
    """Registra una implementación de feature (`impl.type`) en el registro global."""
    type_name = getattr(impl, "type", None)
    if not type_name:
        raise Hk3dError("FeatureImpl sin atributo 'type'")
    _IMPLS[type_name] = impl
    return impl


def unregister_impl(type_name):
    """Quita una implementación del registro global (no falla si no estaba)."""
    _IMPLS.pop(type_name, None)


def registered_impls():
    """Devuelve una copia {type: impl} del registro global."""
    return dict(_IMPLS)


def _ref_feature_id(ref):
    if isinstance(ref, str):
        return ref
    if isinstance(ref, dict):
        return ref.get("feature_id")
    return getattr(ref, "feature_id", None)


def topo_order(doc):
    """Devuelve los feature.id en orden topológico (dependencias primero).

    Los empates entre features independientes se resuelven por orden de creación
    del documento. Un input que apunta a una feature inexistente no es una arista
    (lo reporta `recompute` como referencia rota). Si hay ciclo lanza
    `CycleError` con los feature.id del ciclo en el mensaje.
    """
    ids = list(doc.features.keys())
    position = {}
    for i, fid in enumerate(ids):
        position[fid] = i
    deps = {}
    dependents = {}
    pending = {}
    for fid in ids:
        feature = doc.features[fid]
        current = []
        for ref in getattr(feature, "inputs", None) or []:
            src = _ref_feature_id(ref)
            if src in doc.features and src not in current:
                current.append(src)
        deps[fid] = current
        pending[fid] = len(current)
        dependents[fid] = []
    for fid in ids:
        for src in deps[fid]:
            dependents[src].append(fid)
    ready = [fid for fid in ids if pending[fid] == 0]
    order = []
    while ready:
        ready.sort(key=lambda fid: position[fid])
        fid = ready.pop(0)
        order.append(fid)
        for nxt in dependents[fid]:
            pending[nxt] -= 1
            if pending[nxt] == 0:
                ready.append(nxt)
    if len(order) != len(ids):
        cycle = _find_cycle(ids, deps, set(order))
        raise CycleError("ciclo en el grafo de features: %s" % " -> ".join(cycle))
    return order


def _find_cycle(ids, deps, done):
    color = {}

    def visit(fid, stack):
        color[fid] = 1
        stack.append(fid)
        for src in deps.get(fid, []):
            if src in done:
                continue
            state = color.get(src, 0)
            if state == 0:
                found = visit(src, stack)
                if found:
                    return found
            elif state == 1:
                start = stack.index(src)
                return stack[start:] + [src]
        stack.pop()
        color[fid] = 2
        return None

    for fid in ids:
        if fid in done or color.get(fid, 0) != 0:
            continue
        found = visit(fid, [])
        if found:
            return found
    return [fid for fid in ids if fid not in done]


def _evaluate_feature_params(feature, doc_parameters):
    params = {}
    for name, value in (getattr(feature, "params", None) or {}).items():
        if isinstance(value, bool) or value is None:
            params[name] = value
        elif isinstance(value, (int, float)):
            params[name] = float(value)
        elif isinstance(value, str):
            params[name] = evaluate(value, doc_parameters)
        else:
            params[name] = value
    return params


def _freeze(value):
    if isinstance(value, dict):
        return tuple(sorted((str(k), _freeze(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if isinstance(value, (str, bytes)):
        return value
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return repr(value)


def _lookup_impl(type_name, impls):
    if impls is not None:
        if hasattr(impls, "get") and not isinstance(impls, dict):
            impl = impls.get(type_name)
            if impl is not None:
                return impl
        elif type_name in impls:
            return impls[type_name]
        if hasattr(impls, "type") and getattr(impls, "type", None) == type_name:
            return impls
    impl = _IMPLS.get(type_name)
    if impl is None:
        raise Hk3dError("no hay implementación registrada para feature type '%s'" % (type_name,))
    return impl


def _state_for(doc, kernel, cache):
    if cache is not None:
        if cache.get("kernel") is not kernel or not isinstance(cache.get("results"), dict):
            cache.clear()
            cache["kernel"] = kernel
            cache["results"] = {}
        return cache
    state = _DOC_STATES.get(doc)
    if state is None or state.get("kernel") is not kernel:
        state = {"kernel": kernel, "results": {}}
        _DOC_STATES[doc] = state
    return state


def recompute(doc, kernel, impls=None, cache=None, raise_broken=True):
    """Aplica las features sucias en orden topológico y devuelve un RecomputeReport.

    Ver el docstring del módulo para el contrato de `ApplyContext`, `impls`,
    `cache`, `raise_broken` y `.broken_refs`.
    """
    order = topo_order(doc)
    state = _state_for(doc, kernel, cache)
    stored = state["results"]
    report = RecomputeReport()
    signatures = {}
    shapes = {}
    for fid in order:
        feature = doc.features[fid]
        impl = _lookup_impl(getattr(feature, "type", None), impls)
        refs = list(getattr(feature, "inputs", None) or [])
        input_shapes = {}
        input_sigs = []
        broken = []
        for ref in refs:
            src = _ref_feature_id(ref)
            if src is None or src not in doc.features or signatures.get(src) is None:
                broken.append(ref)
                continue
            if src not in input_shapes:
                input_shapes[src] = shapes.get(src)
                input_sigs.append(signatures[src])
        if broken:
            for ref in broken:
                entry = {
                    "feature_id": _ref_feature_id(ref),
                    "topo_id": ref.get("topo_id") if isinstance(ref, dict) else getattr(ref, "topo_id", None),
                    "kind": (ref.get("kind") if isinstance(ref, dict) else getattr(ref, "kind", None)) or "face",
                    "reason": "not_found",
                }
                report.broken_refs.append(entry)
            if raise_broken:
                first = report.broken_refs[0]
                raise BrokenReference(
                    first["feature_id"],
                    first["topo_id"],
                    kind=first["kind"],
                    reason=first["reason"],
                )
            report.skipped.append(fid)
            signatures[fid] = None
            stored.pop(fid, None)
            continue
        params = _evaluate_feature_params(feature, doc.parameters)
        signature = (
            getattr(feature, "type", None),
            _freeze(params),
            tuple(
                (
                    _ref_feature_id(ref),
                    ref.get("topo_id") if isinstance(ref, dict) else getattr(ref, "topo_id", None),
                    ref.get("kind") if isinstance(ref, dict) else getattr(ref, "kind", None),
                )
                for ref in refs
            ),
            tuple(input_sigs),
        )
        previous = stored.get(fid)
        if previous is not None and previous[0] == signature:
            result = previous[1]
        else:
            ctx = ApplyContext(doc, feature, kernel, params, tuple(refs), input_shapes)
            result = impl.apply(ctx)
            if result is None:
                raise Hk3dError(
                    "la feature '%s' (%s) no devolvió Result" % (fid, getattr(feature, "type", None))
                )
            if not isinstance(result, Result):
                result = Result(shape=result, feature_id=fid, type=getattr(feature, "type", None))
            report.applied.append(fid)
        stored[fid] = (signature, result)
        signatures[fid] = signature
        shapes[fid] = result.shape
        report[fid] = result
    return report
