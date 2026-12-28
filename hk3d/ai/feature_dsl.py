# -*- coding: utf-8 -*-
"""DSL de features (S2 de M7): NL → grafo de features paramétrico, NO malla.

Esquema::

    {
      "name": "viga",
      "parameters": {"L": 300.0, "B": 25.4, "H": 25.4},
      "features": [
        {"name": "croquis", "type": "sketch",  "params": {...}},
        {"name": "viga",    "type": "extrude", "params": {"depth": "L"},
         "inputs": ["croquis"]}
      ]
    }

- `type` pertenece a la lista cerrada de M3 (croquis + 9 features).
- `params` de primer nivel pueden ser expresiones de hk3d/core/parameters.py.
- `inputs` son nombres lógicos de features previas (o
  `{"feature": nombre, "topo_id": ..., "kind": ...}`).
- Cualquier contenido de malla (claves `mesh`, `vertices`, `triangles`,
  `elements`, `nodes`, `faces`, `stl`, o texto STL) se rechaza con
  `ValidationError` nombrando la clave prohibida.
"""

from ..core.errors import ExpressionError, Hk3dError
from ..core.model import Document, Feature
from ..core.parameters import evaluate
from ..core.topo_id import Ref

#: Tipos de feature admitidos (la lista cerrada de M3).
TIPOS = (
    "sketch",
    "extrude",
    "revolve",
    "fillet",
    "shell",
    "chamfer",
    "boolean",
    "hole",
    "pattern",
    "mirror",
    "loft",
    "sweep",
)

#: Claves que delatan una malla (prohibidas en el DSL).
CLAVES_PROHIBIDAS = (
    "mesh",
    "vertices",
    "triangles",
    "elements",
    "nodes",
    "faces",
    "stl",
    "polygons",
    "voxels",
)

#: Marcas de texto STL / malla ASCII.
MARCAS_STL = ("facet normal", "solid ")


class ValidationError(Hk3dError):
    """El DSL no cumple el esquema (clave prohibida, tipo desconocido, etc.)."""


def _clave_prohibida(valor, ruta="dsl"):
    """Busca claves de malla en cualquier nivel; devuelve la primera o None."""
    if isinstance(valor, dict):
        for clave, sub in valor.items():
            nombre = str(clave).lower()
            if nombre in CLAVES_PROHIBIDAS:
                return "%s.%s" % (ruta, clave)
            hallada = _clave_prohibida(sub, "%s.%s" % (ruta, clave))
            if hallada:
                return hallada
    elif isinstance(valor, (list, tuple)):
        for indice, sub in enumerate(valor):
            hallada = _clave_prohibida(sub, "%s[%d]" % (ruta, indice))
            if hallada:
                return hallada
    elif isinstance(valor, str):
        minusculas = valor.lower()
        for marca in MARCAS_STL:
            if marca in minusculas:
                return "%s (texto STL)" % ruta
    return None


def _validar_expresiones(params, documento_params):
    """Evalúa las expresiones de primer nivel (como lo hace el núcleo).

    Si una expresión falla, se adjuntan los `params` de la feature culpable
    a la excepción para que el loop de reparación pueda reinyectarlos.
    """
    for nombre, valor in (params or {}).items():
        if isinstance(valor, bool) or valor is None:
            continue
        if isinstance(valor, (int, float)):
            continue
        if isinstance(valor, str):
            try:
                evaluate(valor, documento_params)
            except ExpressionError as exc:
                exc.params = dict(params or {})
                exc.param_name = nombre
                raise


def validate_dsl(dsl):
    """Valida el DSL y devuelve la forma normalizada (dict con features lista)."""
    if not isinstance(dsl, dict):
        raise ValidationError("el DSL debe ser un objeto, no %s" % type(dsl).__name__)
    prohibida = _clave_prohibida(dsl)
    if prohibida:
        raise ValidationError(
            "el DSL no puede contener malla: clave prohibida '%s'" % prohibida
        )
    for clave in dsl:
        if clave.lower() in CLAVES_PROHIBIDAS:
            raise ValidationError(
                "el DSL no puede contener malla: clave prohibida '%s'" % clave
            )

    parametros = dsl.get("parameters") or {}
    if not isinstance(parametros, dict):
        raise ValidationError("'parameters' debe ser un objeto")
    for nombre, valor in parametros.items():
        if isinstance(valor, str):
            evaluate(valor, {k: v for k, v in parametros.items() if k != nombre})

    features = dsl.get("features")
    if not isinstance(features, list) or not features:
        raise ValidationError("'features' debe ser una lista no vacía")
    for indice, espec in enumerate(features):
        if not isinstance(espec, dict):
            raise ValidationError("features[%d] debe ser un objeto" % indice)
        tipo = espec.get("type")
        if tipo not in TIPOS:
            raise ValidationError(
                "features[%d]: tipo de feature desconocido %r (disponibles: %s)"
                % (indice, tipo, ", ".join(TIPOS))
            )
        nombre = espec.get("name")
        if not nombre or not isinstance(nombre, str):
            raise ValidationError("features[%d]: falta 'name' (nombre lógico)" % indice)
        params = espec.get("params") or {}
        if not isinstance(params, dict):
            raise ValidationError("features[%d]: 'params' debe ser un objeto" % indice)
        _validar_expresiones(params, parametros)
        for ref in espec.get("inputs") or []:
            if isinstance(ref, str):
                continue
            if isinstance(ref, dict) and isinstance(ref.get("feature"), str):
                continue
            raise ValidationError(
                "features[%d]: 'inputs' inválido (%r); usá un nombre lógico o "
                "{'feature': nombre, ...}" % (indice, ref)
            )
    return dsl


def _refs_de_la_feature(inputs, ids_por_nombre, tipos_por_nombre):
    """Resuelve los nombres lógicos a `Ref` del núcleo."""
    refs = []
    for entrada in inputs or []:
        if isinstance(entrada, str):
            nombre, topo_id, kind = entrada, None, "face"
        else:
            nombre = entrada.get("feature")
            topo_id = entrada.get("topo_id")
            kind = entrada.get("kind") or "face"
        if nombre not in ids_por_nombre:
            raise ValidationError(
                "input '%s' no corresponde a una feature anterior del DSL" % nombre
            )
        if topo_id is None:
            topo_id = "profile" if tipos_por_nombre.get(nombre) == "sketch" else "body"
        refs.append(Ref(ids_por_nombre[nombre], topo_id, kind))
    return refs


def build_document(dsl):
    """Construye el `Document` de HK3D a partir del DSL validado."""
    validate_dsl(dsl)
    documento = Document(
        name=dsl.get("name") or "documento DSL",
        parameters=dict(dsl.get("parameters") or {}),
    )
    ids_por_nombre = {}
    tipos_por_nombre = {}
    for indice, espec in enumerate(dsl["features"]):
        nombre = espec["name"]
        if nombre in ids_por_nombre:
            raise ValidationError("nombre lógico de feature repetido: %r" % nombre)
        refs = _refs_de_la_feature(
            espec.get("inputs"), ids_por_nombre, tipos_por_nombre
        )
        feature = Feature(
            type=espec["type"],
            name=nombre,
            params=dict(espec.get("params") or {}),
            inputs=refs,
        )
        documento.add_feature(feature)
        ids_por_nombre[nombre] = feature.id
        tipos_por_nombre[nombre] = espec["type"]
    return documento


def clavos_prohibidos(dsl):
    """Lista de claves prohibidas presentes en el DSL (vacía si está limpio)."""
    encontradas = []

    def recorrer(valor):
        if isinstance(valor, dict):
            for clave, sub in valor.items():
                if str(clave).lower() in CLAVES_PROHIBIDAS:
                    encontradas.append(str(clave))
                recorrer(sub)
        elif isinstance(valor, (list, tuple)):
            for sub in valor:
                recorrer(sub)

    recorrer(dsl)
    return encontradas
