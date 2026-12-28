# -*- coding: utf-8 -*-
"""Documento de diseño de HK3D, feature, resultado de recompute y hash geométrico.

Contratos (docs/EJECUCION.md «Interfaces clave»):

- `Repository`: contenedor en memoria (`repo_id` uuid4, `name`).
- `Document`: `id` uuid4, `name`, `parameters` ({nombre: valor/expresión en
  unidades internas mm/deg/N/MPa}), `features` ({id: Feature} en orden de
  creación), `version`; `add_feature`, `remove_feature`, `to_dict`,
  `from_dict`.
- `Feature`: `id` uuid4, `name`, `type`, `params` (incluye expresiones como
  "L/2"; alias de lectura `parameters`), `inputs` (lista de `Ref` de
  hk3d/core/topo_id.py; se serializan por duck typing).
- `Result`: shape opaco + metadatos que devuelve el recompute.
- `geometry_hash(doc, kernel)`: SHA-256 del resultado geométrico (S5).

`geometry_hash` consume del kernel, por duck typing: `kernel.volume(shape) -> float`,
`kernel.area(shape) -> float`, `kernel.bounding_box(shape) -> (xmin, ymin, zmin,
xmax, ymax, zmax)` y `kernel.tessellate(shape)` -> objeto con `.vertices`
(lista de (x, y, z)), `.triangles` (lista de (i, j, k)) y, opcionalmente,
`.triangle_topo_ids` (lista de str paralela a `.triangles`). Longitudes,
áreas, volúmenes y coordenadas se cuantizan a 1e-6 (mm, mm², mm³) y el teselado
se canoniza geométricamente (rotación canónica de cada triángulo y orden de
triángulos), de modo que el hash es independiente de la memoria, del orden de las
caras y de los identificadores: solo depende de la geometría resultante.

Depende de: hk3d/core/parameters.py y hk3d/core/graph.py (import perezoso dentro
de `geometry_hash`) y hk3d/core/errors.py. No importa hk3d/kernel/*.
"""

import hashlib
import uuid
from dataclasses import dataclass

_QUANT = 1000000.0  # 1e-6 unidades internas (mm)


class Repository(object):
    """Contenedor en memoria de documentos."""

    def __init__(self, name):
        self.repo_id = str(uuid.uuid4())
        self.name = str(name)
        self.documents = {}

    def add_document(self, doc):
        if doc.id in self.documents:
            raise ValueError("documento duplicado: %s" % doc.id)
        self.documents[doc.id] = doc
        return doc


def _ref_to_dict(ref):
    if isinstance(ref, dict):
        return dict(ref)
    return {
        "feature_id": getattr(ref, "feature_id", None),
        "topo_id": getattr(ref, "topo_id", None),
        "kind": getattr(ref, "kind", "face"),
    }


@dataclass(frozen=True)
class _RefValue(object):
    """Doble mínimo de hk3d/core/topo_id.Ref (solo si ese módulo no está disponible)."""

    feature_id: str
    topo_id: str
    kind: str = "face"


def _ref_from_dict(data):
    if not isinstance(data, dict):
        raise ValueError("referencia inválida (se esperaba objeto): %r" % (data,))
    if "feature_id" not in data or "topo_id" not in data:
        raise ValueError("referencia inválida (faltan feature_id/topo_id): %r" % (data,))
    feature_id = data["feature_id"]
    topo_id = data["topo_id"]
    kind = data.get("kind", "face")
    Ref = None
    try:
        from .topo_id import Ref as _Ref
        Ref = _Ref
    except Exception:
        Ref = None
    if Ref is not None:
        for call in (
            lambda: Ref(feature_id=feature_id, topo_id=topo_id, kind=kind),
            lambda: Ref(feature_id, topo_id, kind),
        ):
            try:
                return call()
            except TypeError:
                continue
    return _RefValue(feature_id=feature_id, topo_id=topo_id, kind=kind)


class Feature(object):
    """Feature del grafo: tipo, parámetros (con expresiones) e inputs referenciados."""

    def __init__(self, type, params=None, inputs=None, id=None, name=None):
        self.id = str(id) if id else str(uuid.uuid4())
        self.type = str(type)
        self.name = str(name) if name is not None else self.type
        self.params = dict(params or {})
        self.inputs = list(inputs or [])

    @property
    def parameters(self):
        """Alias de lectura de `params`."""
        return self.params

    def to_dict(self):
        return {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "params": dict(self.params),
            "inputs": [_ref_to_dict(ref) for ref in self.inputs],
        }

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("feature inválida (se esperaba objeto): %r" % (data,))
        if "type" not in data or "id" not in data:
            raise ValueError("feature inválida (faltan id/type): %r" % (data,))
        params = data.get("params")
        if params is None:
            params = data.get("parameters") or {}
        inputs = [_ref_from_dict(ref) for ref in (data.get("inputs") or [])]
        return cls(
            type=data["type"],
            params=params,
            inputs=inputs,
            id=data["id"],
            name=data.get("name"),
        )


class Document(object):
    """Documento de diseño (unidades internas mm/deg/N/MPa).

    No define `__eq__`/`__hash__`: la identidad es la del objeto (el recompute
    incremental indexa su caché por documento) y la igualdad de contenido se
    compara con `to_dict()`.
    """

    def __init__(self, name="documento", parameters=None, features=None, id=None, version=0):
        self.id = str(id) if id else str(uuid.uuid4())
        self.name = str(name)
        self.parameters = dict(parameters or {})
        self.features = {}
        self.version = int(version)
        if features:
            items = features.values() if isinstance(features, dict) else features
            for feature in items:
                self.add_feature(feature)

    def add_feature(self, feat):
        """Agrega una feature al final (orden de creación) y la devuelve."""
        if not hasattr(feat, "id"):
            raise TypeError("add_feature espera un Feature, no %r" % (type(feat).__name__,))
        if feat.id in self.features:
            raise ValueError("feature duplicada: %s" % feat.id)
        self.features[feat.id] = feat
        return feat

    def remove_feature(self, feat_id):
        if feat_id not in self.features:
            raise KeyError(feat_id)
        del self.features[feat_id]

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "parameters": dict(self.parameters),
            "features": [feat.to_dict() for feat in self.features.values()],
        }

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("documento inválido (se esperaba objeto)")
        doc = cls(
            name=data.get("name", "documento"),
            parameters=data.get("parameters") or {},
            id=data.get("id"),
            version=data.get("version", 0),
        )
        feats = data.get("features") or []
        if isinstance(feats, dict):
            feats = list(feats.values())
        for feat_data in feats:
            doc.add_feature(Feature.from_dict(feat_data))
        return doc


class Result(object):
    """Resultado de aplicar una feature: `shape` opaco + metadatos del recompute."""

    def __init__(self, shape=None, feature_id=None, type=None, meta=None):
        self.shape = shape
        self.feature_id = feature_id
        self.type = type
        self.meta = dict(meta or {})

    def __repr__(self):
        return "Result(feature_id=%r, type=%r)" % (self.feature_id, self.type)


def _q(value):
    """Cuantiza un valor a 1e-6 unidades internas (entero)."""
    return int(round(float(value) * _QUANT))


def _is_geometry(shape):
    """True si `shape` es una forma del kernel (no un croquis ni un valor).

    Las features de croquis devuelven listas de puntos o None; el hash
    geométrico solo considera sólidos y láminas.
    """
    return shape is not None and not isinstance(shape, (list, tuple, dict))


def _shape_digest(shape, kernel):
    """Texto canónico de un shape: volumen, área, caja y teselado cuantizados."""
    lines = [
        "volume=%d" % _q(kernel.volume(shape)),
        "area=%d" % _q(kernel.area(shape)),
        "bbox=" + ",".join(str(_q(v)) for v in kernel.bounding_box(shape)),
    ]
    tess = kernel.tessellate(shape)
    vertices = list(getattr(tess, "vertices", None) or [])
    triangles = list(getattr(tess, "triangles", None) or [])
    topo_ids = list(getattr(tess, "triangle_topo_ids", None) or [])
    tri_texts = []
    for i, tri in enumerate(triangles):
        topo_id = topo_ids[i] if i < len(topo_ids) else ""
        pts = []
        for idx in tri:
            vertex = vertices[int(idx)]
            pts.append((_q(vertex[0]), _q(vertex[1]), _q(vertex[2])))
        # Rotación canónica del triángulo (preserva la orientación) para no
        # depender del índice de vértice ni del orden de la malla.
        rotations = [tuple(pts[k:] + pts[:k]) for k in range(3)]
        canon = min(rotations)
        flat = tuple(c for point in canon for c in point)
        tri_texts.append("%s:%d,%d,%d,%d,%d,%d,%d,%d,%d" % ((topo_id,) + flat))
    tri_texts.sort()
    lines.extend(tri_texts)
    return "\n".join(lines)


def geometry_hash(doc, kernel, impls=None):
    """SHA-256 hexadecimal determinista de la geometría resultante del documento.

    Consume del kernel (duck typing): `volume`, `area`, `bounding_box`,
    `tessellate`. Recomputa con `graph.recompute` (solo aplica lo sucio; usa
    `impls` si se pasa) y hashea, por shape resultante, volumen, área, caja
    envolvente y triángulos con vértices cuantizados a 1e-6 mm; los textos
    canónicos por shape se ordenan antes de hashear, así que el resultado no
    depende de la memoria, del orden de memoria de las features ni de los
    identificadores. Referencias rotas: se agrega una línea "broken:<feature_id>".
    """
    from .graph import recompute

    # raise_broken=False: el hash registra las refs rotas como "broken:<fid>:<topo_id>".
    report = recompute(doc, kernel, impls=impls, raise_broken=False)
    parts = [
        _shape_digest(result.shape, kernel)
        for result in report.values()
        if _is_geometry(result.shape)
    ]
    for entry in report.broken_refs:
        parts.append("broken:%s:%s" % (entry.get("feature_id"), entry.get("topo_id")))
    parts.sort()
    digest = hashlib.sha256()
    digest.update(b"hk3d-geometry/1\n")
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()
