# -*- coding: utf-8 -*-
"""Base de las features de HK3D (S3) y registro de `TopoId` por feature (S4/T6).

Contrato (`docs/EJECUCION.md`, «Interfaces clave»): cada tipo de feature
implementa `FeatureImpl` con `type` (coincide con `Feature.type`) y
`apply(ctx) -> Result`. `apply` ejecuta `compute(ctx)` — que implementa cada
módulo de tipo — y, si el resultado es geometría, registra sus sub-formas en el
`TopoId` del documento (`hk3d/core/topo_id.py`) para que las `Ref` de las
features aguas abajo resuelvan por `topo_id` (S4/T6).

`ApplyContext` (construido por `hk3d/core/graph.py::recompute`) expone `doc`,
`feature`, `kernel`, `params` (evaluados contra `doc.parameters`), `refs` (tupla
de `Ref`) e `input_shapes` ({feature_id: shape}).

Helpers para las implementaciones concretas:

- `is_geometry(shape)`: True si es una forma del kernel (no una lista de puntos
  de croquis ni None).
- `document_topo(doc)`: `TopoId` del documento (uno por documento, persistente
  entre recomputes).
- `resolve_ref(ctx, ref)` / `resolve_refs(ctx, kinds)` / `selector_shapes`:
  sub-formas físicas de las `Ref` (lanza `BrokenReference` si no resuelven;
  nunca elige otra en silencio).
- `body_shape(ctx)`: forma base que modifica la feature.
- `profile_input(ctx)`: perfil 2D (lista de puntos del croquis o cara).
- `geometry_inputs(ctx)`: formas de entrada en orden de `ctx.refs`.
- `number_param`, `vector_param`, `text_option`, `flag_option`: lectura de
  parámetros con validación. Las opciones de **texto** viajan anidadas en un
  `dict` de `params` (p. ej. `{"operation": {"kind": "cut"}}`) porque el núcleo
  evalúa todo string de primer nivel como expresión numérica.

Depende de: hk3d/core/{errors,graph,model,topo_id}.py.
"""

import weakref

from ..core.errors import BrokenReference, Hk3dError
from ..core.graph import ApplyContext
from ..core.model import Result
from ..core.topo_id import TopoId

__all__ = [
    "ApplyContext",
    "BODY_TOPO_ID",
    "FeatureImpl",
    "body_shape",
    "document_topo",
    "feature_label",
    "flag_option",
    "geometry_inputs",
    "is_body_ref",
    "is_geometry",
    "number_param",
    "profile_input",
    "register_shape",
    "resolve_ref",
    "resolve_refs",
    "same_shape",
    "selector_shapes",
    "text_option",
    "vector_param",
]

#: `topo_id` convencional de una `Ref` que apunta al cuerpo completo de una
#: feature (no a una sub-forma): el grafo la usa como dependencia y la feature
#: recibe la forma entera sin pasar por `TopoId.resolve`.
BODY_TOPO_ID = "body"

#: Valor centinela para distinguir «parámetro ausente» de un valor dado.
_MISSING = object()

#: Claves donde puede viajar el valor de una opción de texto anidada.
_OPTION_KEYS = ("kind", "value", "option", "type", "name")

#: Un `TopoId` por documento (identidad del Document), vivo mientras el
#: documento lo esté: los `topo_id` registrados deben sobrevivir a los
#: recomputes incrementales.
_TOPO_STATES = weakref.WeakKeyDictionary()


# ------------------------------------------------------------ utilidades ----


def is_geometry(shape):
    """True si `shape` es una forma del kernel (no geometría de croquis ni None)."""
    return shape is not None and not isinstance(shape, (list, tuple, dict))


def same_shape(a, b):
    """True si `a` y `b` son el mismo objeto de forma (evita duplicados).

    Se compara por identidad: las formas del kernel son opacas y no definen
    igualdad estructural (`TopoDS_Shape.IsSame` es del kernel, no de Python).
    """
    return a is b


def feature_label(ctx):
    """Etiqueta legible de la feature de `ctx` para los mensajes de error."""
    feature = getattr(ctx, "feature", None)
    return "la feature %r (%s)" % (
        getattr(feature, "id", None),
        getattr(feature, "type", None),
    )


# ------------------------------------------------------------ TopoId -------


def document_topo(doc):
    """`TopoId` del documento (se crea la primera vez y persiste por documento)."""
    topo = _TOPO_STATES.get(doc)
    if topo is None:
        topo = TopoId()
        _TOPO_STATES[doc] = topo
    return topo


def register_shape(doc, shape, feature_id, operation="body"):
    """Registra las sub-formas de `shape` en el `TopoId` del documento (S4/T6).

    No hace nada si `shape` no es geometría (p. ej. el perfil de un croquis).
    Devuelve el `TopoId` del documento o None.
    """
    if not is_geometry(shape):
        return None
    topo = document_topo(doc)
    topo.register(shape, feature_id, operation=operation)
    return topo


def is_body_ref(ref):
    """True si la `Ref` apunta al cuerpo completo (`topo_id == BODY_TOPO_ID`)."""
    return getattr(ref, "topo_id", None) == BODY_TOPO_ID


def resolve_ref(ctx, ref):
    """Sub-forma física referenciada por `ref`, o `BrokenReference` (S4).

    Una `Ref` al cuerpo completo (`is_body_ref`) devuelve la forma entera de la
    feature referenciada, sin resolver `topo_id`.

    `TopoId.resolve` busca en la geometría vigente (el último shape
    registrado), así que antes se registra la forma fuente de la `Ref`: sus
    sub-formas conservan su `topo_id` (firma idéntica → misma procedencia) y
    las que cambiaron aguas arriba se resuelven por firma geométrica.
    """
    feature_id = getattr(ref, "feature_id", None)
    topo_id = getattr(ref, "topo_id", None)
    kind = getattr(ref, "kind", "face")
    source = ctx.input_shapes.get(feature_id)
    if not is_geometry(source):
        raise BrokenReference(feature_id, topo_id, kind=kind, reason="not_found")
    if is_body_ref(ref):
        return source
    topo = document_topo(ctx.doc)
    topo.register(source, feature_id)
    return topo.resolve(feature_id, topo_id)


def resolve_refs(ctx, kinds=None):
    """Sub-formas resueltas de las `Ref` de `ctx` cuyo `kind` está en `kinds`.

    Las `Ref` al cuerpo completo (`is_body_ref`) no son selectoras: se omiten.
    """
    selected = []
    for ref in ctx.refs:
        if is_body_ref(ref):
            continue
        kind = getattr(ref, "kind", "face")
        if kinds is not None and kind not in kinds:
            continue
        selected.append(resolve_ref(ctx, ref))
    return selected


def selector_shapes(ctx, kinds):
    """Sub-formas selectoras (aristas o caras) de las `Ref` de la feature.

    Devuelve `None` si la feature no declara `Ref` (el kernel aplica la
    operación a todas las sub-formas del tipo). Si declara `Ref` de otro `kind`
    lanza `Hk3dError`: una `Ref` mal tipada nunca opera en silencio.
    """
    selectors = [ref for ref in ctx.refs if not is_body_ref(ref)]
    if not selectors:
        return None
    kinds = tuple(kinds)
    selected = resolve_refs(ctx, kinds)
    if not selected:
        raise Hk3dError(
            "%s espera Ref de tipo %s y no recibió ninguna"
            % (feature_label(ctx), "/".join(kinds))
        )
    return selected


# ------------------------------------------------------------ entradas -----


def geometry_inputs(ctx):
    """Formas de entrada que son geometría, en orden de `ctx.refs` y sin duplicar."""
    shapes = []
    for ref in ctx.refs:
        shape = ctx.input_shapes.get(getattr(ref, "feature_id", None))
        if is_geometry(shape) and not any(same_shape(shape, other) for other in shapes):
            shapes.append(shape)
    return shapes


def body_shape(ctx):
    """Forma base sobre la que opera una feature que modifica un cuerpo.

    Orden: (1) `params["body"]` si es un dict con `feature_id` (permite operar
    sobre una forma que no es la de las `Ref` selectoras); (2) la forma de la
    feature de la primera `Ref` que sea geometría; (3) la primera entrada que
    sea geometría.
    """
    explicit = ctx.params.get("body")
    feature_id = None
    if isinstance(explicit, dict):
        feature_id = explicit.get("feature_id")
    elif isinstance(explicit, (list, tuple)) and explicit:
        feature_id = explicit[0]
    if feature_id is not None:
        shape = ctx.input_shapes.get(feature_id)
        if not is_geometry(shape):
            raise Hk3dError(
                "%s declara body=%r pero esa feature no es una entrada con geometría"
                % (feature_label(ctx), feature_id)
            )
        return shape
    for ref in ctx.refs:
        shape = ctx.input_shapes.get(getattr(ref, "feature_id", None))
        if is_geometry(shape):
            return shape
    raise Hk3dError("%s necesita una forma de entrada" % (feature_label(ctx),))


def profile_input(ctx):
    """Perfil 2D de la feature: `params["profile"]` o la forma de la primera `Ref`.

    El Result de una feature de croquis es la lista de puntos del contorno
    exterior cerrado (`hk3d/sketch/feature.py`), que el kernel acepta directo.
    """
    explicit = ctx.params.get("profile")
    if explicit is not None:
        return explicit
    for ref in ctx.refs:
        shape = ctx.input_shapes.get(getattr(ref, "feature_id", None))
        if shape is not None and not isinstance(shape, dict):
            return shape
    return None


# ---------------------------------------------------------- parámetros -----


def number_param(ctx, names, default=_MISSING):
    """Primer parámetro numérico de `names` en `ctx.params` (float)."""
    if isinstance(names, str):
        names = (names,)
    for name in names:
        if name in ctx.params and ctx.params[name] is not None:
            value = ctx.params[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise Hk3dError(
                    "parámetro '%s' inválido en %s: %r (se esperaba número)"
                    % (name, feature_label(ctx), value)
                )
            return float(value)
    if default is _MISSING:
        raise Hk3dError("falta el parámetro '%s' en %s" % (names[0], feature_label(ctx)))
    return float(default)


def vector_param(ctx, name, default=_MISSING):
    """Parámetro vectorial de 3 componentes (`[x, y, z]`) como tupla de floats."""
    value = ctx.params.get(name, _MISSING)
    if value is _MISSING or value is None:
        if default is _MISSING:
            raise Hk3dError("falta el parámetro vectorial '%s' en %s" % (name, feature_label(ctx)))
        return tuple(float(component) for component in default)
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise Hk3dError(
            "parámetro '%s' inválido en %s: %r (se esperaba [x, y, z])"
            % (name, feature_label(ctx), value)
        )
    components = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise Hk3dError(
                "parámetro '%s' inválido en %s: componente no numérica %r"
                % (name, feature_label(ctx), component)
            )
        components.append(float(component))
    return tuple(components)


def text_option(ctx, names, default=_MISSING, choices=None):
    """Opción de texto anidada en un `dict` de `params` (nunca string de primer nivel).

    Busca en `ctx.params` el dict `names` (p. ej. `params["operation"]`) y lee
    su clave `"kind"`, `"value"`, `"option"`, `"type"`, `"name"` o el propio
    nombre de la clave.
    """
    if isinstance(names, str):
        names = (names,)
    raw = _MISSING
    for name in names:
        candidate = ctx.params.get(name)
        if not isinstance(candidate, dict):
            continue
        for key in _OPTION_KEYS + tuple(names):
            if key in candidate and candidate[key] is not None:
                raw = candidate[key]
                break
        if raw is not _MISSING:
            break
    if raw is _MISSING:
        if default is _MISSING:
            raise Hk3dError(
                "falta la opción '%s' en %s: va anidada en un dict, "
                "p. ej. {\"%s\": {\"kind\": \"...\"}}" % (names[0], feature_label(ctx), names[0])
            )
        raw = default
    if not isinstance(raw, str):
        raise Hk3dError(
            "la opción '%s' de %s debe ser texto dentro de un dict (recibido %r)"
            % (names[0], feature_label(ctx), raw)
        )
    value = raw.strip().lower()
    if choices is not None and value not in choices:
        raise Hk3dError(
            "opción '%s' inválida en %s: %r (use %s)"
            % (names[0], feature_label(ctx), raw, ", ".join(choices))
        )
    return value


def flag_option(ctx, names, default=False, key="value"):
    """Bandera booleana anidada en un `dict` de `params` (p. ej. `{"mirror": {"merge": false}}`)."""
    if isinstance(names, str):
        names = (names,)
    for name in names:
        candidate = ctx.params.get(name)
        if isinstance(candidate, dict):
            if key in candidate:
                return bool(candidate[key])
            return bool(candidate)
    return bool(default)


# ------------------------------------------------------------- feature -----


class FeatureImpl(object):
    """Implementación de un tipo de feature del grafo (S3).

    `apply(ctx)` es el punto de entrada de `hk3d/core/graph.py::recompute`:
    ejecuta `compute(ctx)` (lo que implementa cada tipo) y registra las
    sub-formas del resultado en el `TopoId` del documento (S4/T6).
    """

    #: tipo de feature (coincide con `Feature.type`).
    type = None

    def apply(self, ctx):
        """Aplica la feature y registra su geometría en el `TopoId` del documento."""
        result = self.compute(ctx)
        if not isinstance(result, Result):
            raise Hk3dError(
                "%s no devolvió Result" % (feature_label(ctx),)
            )
        if result.feature_id is None:
            result.feature_id = ctx.feature.id
        if result.type is None:
            result.type = self.type
        register_shape(ctx.doc, result.shape, ctx.feature.id, operation=str(self.type))
        return result

    def compute(self, ctx):
        """Calcula el `Result` de la feature (lo implementa cada tipo)."""
        raise NotImplementedError(
            "FeatureImpl '%s' no implementa compute(ctx)" % (self.type,)
        )
