# -*- coding: utf-8 -*-
"""Entidades 2D serializables del croquis (S1).

Un croquis vive como una `Feature` de tipo `"sketch"` cuyos `params` son
`Sketch.to_dict()`: `{"plane": {...}, "points": [...], "entities": [...],
"constraints": [...]}` y se persiste en el formato `hk3d/1` de
`hk3d/core/serialize.py`.

Nota sobre el núcleo M2 (`hk3d/core/graph.py::_evaluate_feature_params`): todo
string de **primer nivel** de `Feature.params` se evalúa como expresión
numérica, mientras que los valores `dict`/`list` se pasan tal cual (sus strings
internos no se evalúan). Por eso el plano de referencia, las entidades y las
restricciones son `dict`/`list` (nunca un string de primer nivel); las
dimensiones del croquis pueden viajar como claves numéricas de primer nivel
(p. ej. `"w": "L/2"`), que el núcleo evalúa e incluye en la firma de recompute.

Las entidades referencian sus puntos **por id** (`Line.p1`/`p2`,
`Circle.center`, `Arc.center/start/end`, `Spline.points`), nunca por índice;
`Sketch.validate()` verifica ids únicos y que toda referencia exista.

Depende de: hk3d/core/errors.py (Hk3dError) y stdlib (`dataclasses`).
"""

import uuid
import math

from dataclasses import dataclass, field
from typing import Any, List, Optional

from ..core.errors import Hk3dError

__all__ = [
    "Arc",
    "Circle",
    "Line",
    "Point",
    "Sketch",
    "Nurbs",
    "arc_points",
    "Spline",
    "default_plane",
    "entity_from_dict",
]


# ------------------------------------------------------------- utilidades ---


def _req_text(data, key):
    if not isinstance(data, dict) or data.get(key) in (None, ""):
        raise Hk3dError("entidad inválida: falta '%s' en %r" % (key, data))
    return str(data[key])


def _number(data, key):
    if not isinstance(data, dict) or key not in data:
        raise Hk3dError("entidad inválida: falta '%s' en %r" % (key, data))
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Hk3dError("valor numérico inválido en '%s': %r" % (key, value))
    return float(value)


def new_id(prefix="id"):
    """Genera un id nuevo (uuid4) con prefijo legible; útil al editar el croquis."""
    return "%s-%s" % (prefix, uuid.uuid4())


def default_plane():
    """Plano de referencia por defecto: plano XY en el origen (dict serializable)."""
    return {
        "name": "XY",
        "origin": [0.0, 0.0, 0.0],
        "normal": [0.0, 0.0, 1.0],
        "x_axis": [1.0, 0.0, 0.0],
    }


def _normalize_plane(plane):
    """Valida y normaliza el plano de referencia del croquis."""
    if plane is None:
        return default_plane()
    if not isinstance(plane, dict):
        raise Hk3dError(
            "plano de croquis inválido (debe ser dict, no %s); el núcleo evalúa "
            "los string de primer nivel de Feature.params como expresión numérica"
            % (type(plane).__name__,)
        )
    out = default_plane()
    out.update(plane)
    for key in ("origin", "normal", "x_axis"):
        value = out.get(key)
        if isinstance(value, (list, tuple)):
            value = list(value)
        if not isinstance(value, list) or len(value) != 3:
            raise Hk3dError("plano de croquis inválido: '%s' debe ser [x, y, z]" % (key,))
        coords = []
        for coord in value:
            if isinstance(coord, bool) or not isinstance(coord, (int, float)):
                raise Hk3dError(
                    "plano de croquis inválido: '%s' tiene una coordenada no numérica: %r"
                    % (key, coord)
                )
            coords.append(float(coord))
        out[key] = coords
    if out["normal"] == [0.0, 0.0, 0.0]:
        raise Hk3dError("plano de croquis inválido: normal nula")
    out["name"] = str(out.get("name") or "XY")
    return out


# -------------------------------------------------------------- entidades ---


@dataclass
class Point:
    """Vértice 2D del croquis; `fixed=True` lo excluye de las variables del solver."""

    id: str
    x: float
    y: float
    fixed: bool = False

    def point_ids(self):
        """Ids de punto referenciados por la entidad (para validación)."""
        return [self.id]

    def to_dict(self):
        return {
            "kind": "point",
            "id": str(self.id),
            "x": float(self.x),
            "y": float(self.y),
            "fixed": bool(self.fixed),
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            id=_req_text(data, "id"),
            x=_number(data, "x"),
            y=_number(data, "y"),
            fixed=bool(data.get("fixed", False)),
        )


@dataclass
class Line:
    """Segmento entre dos puntos referenciados por id."""

    id: str
    p1: str
    p2: str

    def point_ids(self):
        return [self.p1, self.p2]

    def to_dict(self):
        return {
            "kind": "line",
            "id": str(self.id),
            "p1": str(self.p1),
            "p2": str(self.p2),
        }

    @classmethod
    def from_dict(cls, data):
        return cls(id=_req_text(data, "id"), p1=_req_text(data, "p1"), p2=_req_text(data, "p2"))


@dataclass
class Circle:
    """Círculo: centro por id de punto y radio (variable del solver)."""

    id: str
    center: str
    radius: float

    def point_ids(self):
        return [self.center]

    def to_dict(self):
        return {
            "kind": "circle",
            "id": str(self.id),
            "center": str(self.center),
            "radius": float(self.radius),
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            id=_req_text(data, "id"),
            center=_req_text(data, "center"),
            radius=_number(data, "radius"),
        )


@dataclass
class Arc:
    """Arco: centro, punto inicial y punto final (los tres por id de punto).

    El solver agrega la ecuación implícita `|start-centro| = |end-centro|`; el
    radio del arco se mide sobre `start`.
    """

    id: str
    center: str
    start: str
    end: str

    def point_ids(self):
        return [self.center, self.start, self.end]

    def to_dict(self):
        return {
            "kind": "arc",
            "id": str(self.id),
            "center": str(self.center),
            "start": str(self.start),
            "end": str(self.end),
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            id=_req_text(data, "id"),
            center=_req_text(data, "center"),
            start=_req_text(data, "start"),
            end=_req_text(data, "end"),
        )


@dataclass
class Spline:
    """Curva de interpolación: lista ordenada de ids de puntos de control."""

    id: str
    points: List[str] = field(default_factory=list)
    closed: bool = False

    def point_ids(self):
        return list(self.points)

    def to_dict(self):
        return {
            "kind": "spline",
            "id": str(self.id),
            "points": [str(pid) for pid in self.points],
            "closed": bool(self.closed),
        }

    @classmethod
    def from_dict(cls, data):
        points = data.get("points")
        if not isinstance(points, (list, tuple)):
            raise Hk3dError("entidad inválida: 'points' de spline debe ser lista de ids")
        return cls(
            id=_req_text(data, "id"),
            points=[str(pid) for pid in points],
            closed=bool(data.get("closed", False)),
        )


@dataclass
class Nurbs:
    """Curva NURBS por puntos de control (M12, S4).

    `control_points`: ids de puntos del croquis (el polígono de control);
    `degree`: grado (entero >= 1); `weights`: pesos opcionales (uno por punto);
    `closed`: si es True la curva cierra volviendo al primer punto de control.
    """

    id: str
    control_points: List[str] = field(default_factory=list)
    degree: int = 3
    weights: List[float] = field(default_factory=list)
    closed: bool = False

    def point_ids(self):
        return list(self.control_points)

    def to_dict(self):
        datos = {
            "kind": "nurbs",
            "id": str(self.id),
            "control_points": [str(pid) for pid in self.control_points],
            "degree": int(self.degree),
            "closed": bool(self.closed),
        }
        if self.weights:
            datos["weights"] = [float(w) for w in self.weights]
        return datos

    @classmethod
    def from_dict(cls, data):
        control = data.get("control_points")
        if not isinstance(control, (list, tuple)) or not control:
            raise Hk3dError(
                "entidad inválida: 'control_points' de nurbs debe ser lista de ids"
            )
        degree = data.get("degree", 3)
        if isinstance(degree, bool) or not isinstance(degree, int) or degree < 1:
            raise Hk3dError(
                "entidad inválida: 'degree' de nurbs debe ser entero >= 1 (recibido %r)"
                % (degree,)
            )
        raw_weights = data.get("weights") or []
        if not isinstance(raw_weights, (list, tuple)):
            raise Hk3dError("entidad inválida: 'weights' de nurbs debe ser lista de números")
        weights = []
        for valor in raw_weights:
            if isinstance(valor, bool) or not isinstance(valor, (int, float)):
                raise Hk3dError(
                    "entidad inválida: peso de nurbs no numérico: %r" % (valor,)
                )
            weights.append(float(valor))
        if weights and len(weights) != len(control):
            raise Hk3dError(
                "entidad inválida: nurbs con %d puntos de control y %d pesos"
                % (len(control), len(weights))
            )
        return cls(
            id=_req_text(data, "id"),
            control_points=[str(pid) for pid in control],
            degree=degree,
            weights=weights,
            closed=bool(data.get("closed", False)),
        )


_ENTITY_CLASSES = {
    "point": Point,
    "line": Line,
    "circle": Circle,
    "arc": Arc,
    "spline": Spline,
    "nurbs": Nurbs,
}


def _infer_kind(data):
    if "control_points" in data:
        return "nurbs"
    if "p1" in data:
        return "line"
    if "start" in data and "end" in data:
        return "arc"
    if "points" in data:
        return "spline"
    if "center" in data:
        return "circle"
    if "x" in data and "y" in data:
        return "point"
    return None


def entity_from_dict(data):
    """Reconstruye una entidad (`Point`/`Line`/`Circle`/`Arc`/`Spline`) desde su dict."""
    if not isinstance(data, dict):
        raise Hk3dError("entidad inválida (se esperaba objeto): %r" % (data,))
    kind = data.get("kind")
    if kind is None:
        kind = _infer_kind(data)
    cls = _ENTITY_CLASSES.get(kind)
    if cls is None:
        raise Hk3dError("tipo de entidad desconocido: %r" % (kind,))
    return cls.from_dict(data)


def arc_points(center, start, end, samples=12):
    """Puntos de un arco CCW de `start` a `end` alrededor de `center` (M13b).

    El barrido va en sentido antihorario desde el ángulo de `start` hasta el de
    `end`; si ambos coinciden se recorre el círculo completo. Devuelve
    `samples + 1` puntos (incluye inicio y fin) en mm.
    """
    cx, cy = float(center[0]), float(center[1])
    sx, sy = float(start[0]), float(start[1])
    ex, ey = float(end[0]), float(end[1])
    radio = math.hypot(sx - cx, sy - cy)
    if radio <= 0.0:
        return [(cx, cy)]
    inicio = math.atan2(sy - cy, sx - cx)
    fin = math.atan2(ey - cy, ex - cx)
    barrido = (fin - inicio) % (2.0 * math.pi)
    if barrido <= 1.0e-12:
        barrido = 2.0 * math.pi
    cantidad = max(1, int(samples))
    return [
        (
            cx + radio * math.cos(inicio + barrido * indice / cantidad),
            cy + radio * math.sin(inicio + barrido * indice / cantidad),
        )
        for indice in range(cantidad + 1)
    ]


# ---------------------------------------------------------------- croquis ---


def _constraint_point_refs(spec):
    refs = []
    points = spec.get("points")
    if isinstance(points, (list, tuple)):
        refs.extend(str(pid) for pid in points)
    if spec.get("point") is not None:
        refs.append(str(spec["point"]))
    return refs


def _constraint_entity_refs(spec):
    refs = []
    entities = spec.get("entities")
    if isinstance(entities, (list, tuple)):
        refs.extend(str(eid) for eid in entities)
    for key in ("entity", "axis"):
        if spec.get(key) is not None:
            refs.append(str(spec[key]))
    return refs


@dataclass
class Sketch:
    """Croquis 2D serializable: plano, puntos, entidades y restricciones.

    `constraints` guarda los dicts tal cual (son datos del documento: p. ej.
    `{"id": "c1", "type": "distance", "points": ["p0", "p1"], "value": 40.0}`).
    """

    points: List[Point] = field(default_factory=list)
    entities: List[Any] = field(default_factory=list)
    constraints: List[dict] = field(default_factory=list)
    plane: Optional[dict] = None

    # ------------------------------------------------------- serialización --

    def to_dict(self):
        """Representación serializable (contenido de los `params` de la feature)."""
        return {
            "plane": _normalize_plane(self.plane),
            "points": [point.to_dict() for point in self.points],
            "entities": [entity.to_dict() for entity in self.entities],
            "constraints": [dict(spec) for spec in self.constraints],
        }

    @classmethod
    def from_dict(cls, data):
        """Reconstruye el croquis desde `Sketch.to_dict()` (ignora claves extra)."""
        if not isinstance(data, dict):
            raise Hk3dError("croquis inválido (se esperaba objeto): %r" % (data,))
        raw_points = data.get("points") or []
        raw_entities = data.get("entities") or []
        raw_constraints = data.get("constraints") or []
        if not isinstance(raw_points, (list, tuple)):
            raise Hk3dError("croquis inválido: 'points' debe ser lista")
        if not isinstance(raw_entities, (list, tuple)):
            raise Hk3dError("croquis inválido: 'entities' debe ser lista")
        if not isinstance(raw_constraints, (list, tuple)):
            raise Hk3dError("croquis inválido: 'constraints' debe ser lista")
        constraints = []
        for spec in raw_constraints:
            if not isinstance(spec, dict):
                raise Hk3dError(
                    "restricción inválida (se esperaba dict): %r" % (spec,)
                )
            constraints.append(dict(spec))
        return cls(
            points=[Point.from_dict(p) for p in raw_points],
            entities=[entity_from_dict(e) for e in raw_entities],
            constraints=constraints,
            plane=_normalize_plane(data.get("plane")),
        )

    # ------------------------------------------------------------ consultas --

    def point_map(self):
        """`{id: Point}` en orden de declaración."""
        return dict((str(p.id), p) for p in self.points)

    def entity_map(self):
        """`{id: entidad}` en orden de declaración."""
        return dict((str(e.id), e) for e in self.entities)

    def validate(self):
        """Verifica ids únicos y que las referencias (por id) existan; lanza Hk3dError."""
        seen = set()
        for point in self.points:
            _check_unique(seen, point.id, "punto")
        for entity in self.entities:
            _check_unique(seen, entity.id, "entidad")
        point_ids = set(str(p.id) for p in self.points)
        entity_ids = set(str(e.id) for e in self.entities)
        for entity in self.entities:
            for pid in entity.point_ids():
                if str(pid) not in point_ids:
                    raise Hk3dError(
                        "la entidad '%s' referencia un punto inexistente: %s"
                        % (entity.id, pid)
                    )
        seen_constraints = set()
        for index, spec in enumerate(self.constraints):
            cid = str(spec.get("id", "c%d" % (index + 1)))
            if cid in seen_constraints:
                raise Hk3dError("restricción duplicada: %s" % cid)
            seen_constraints.add(cid)
            for pid in _constraint_point_refs(spec):
                if pid not in point_ids:
                    raise Hk3dError(
                        "la restricción '%s' referencia un punto inexistente: %s"
                        % (cid, pid)
                    )
            for eid in _constraint_entity_refs(spec):
                if eid not in entity_ids:
                    raise Hk3dError(
                        "la restricción '%s' referencia una entidad inexistente: %s"
                        % (cid, eid)
                    )
        return True


def _check_unique(seen, identifier, label):
    key = str(identifier)
    if key in seen:
        raise Hk3dError("id duplicado de %s: %s" % (label, key))
    seen.add(key)
