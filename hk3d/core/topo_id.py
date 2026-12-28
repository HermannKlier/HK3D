# -*- coding: utf-8 -*-
"""Naming persistente `TopoId`: referencias estables al cambiar aguas arriba (TNP).

Cada sub-forma de un shape recibe un `topo_id` con dos componentes:

- **procedencia**: `(uuid de la feature que la creó, operación, índice)`;
- **firma geométrica**: tipo de superficie/curva, área o longitud, normal,
  centroide, caja envolvente y hash de adyacencia (qué caras/aristas la tocan).

`register(shape, feature_id)` numera las caras, aristas y vértices del shape y
propaga la procedencia de la registración anterior: una sub-forma que sobrevive
con la misma geometría conserva su id; un fragmento o una cara fusionada
hereda la procedencia de la cara original (así el renombrado queda registrado).

`resolve(feature_id, topo_id)` busca la sub-forma física en la geometría
vigente (el último shape registrado) aplicando, **en este orden**:

- **(a) proveniencia exacta**: candidato con la misma procedencia y firma
  compatible (área/longitud ±0.5 %, mismo tipo de superficie, normal ≤ 2°);
- **(b) firma**: candidatos del mismo tipo con área/longitud dentro de ±0.5 % y
  normal ≤ 2°; gana la menor distancia de firma; empate dentro de tolerancia →
  `BrokenReference(reason="ambiguous")`;
- **(c) partición (face split)**: fragmentos de la misma procedencia que cubren
  la firma original dentro de ±0.5 % y con un único fragmento dominante
  (área ≥ 50 % de la original);
- **(d) fusión (face merge)**: candidato del mismo tipo, normal compatible,
  área ≥ la original y caja que contiene la original;
- **(e) arista reindexada**: mismos puntos extremos y mismo tipo de curva.

Toda ausencia o empate lanza `BrokenReference(feature_id, topo_id, kind,
reason)`; nunca se elige una sub-forma en silencio (S4).

Depende de: `hk3d/core/errors.py` + OCP vía `hk3d/kernel/shapes.py`. No depende
de model/serialize/graph/history.
"""

import hashlib
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..kernel.shapes import (
    angle_between_deg,
    bbox_contains,
    curve_form,
    edge_centroid,
    edge_endpoints,
    edge_length,
    face_area,
    face_centroid,
    face_normal,
    point_distance,
    shape_bbox,
    surface_form,
    unique_subshapes,
    vertex_point,
)
from .errors import BrokenReference

KINDS = ("face", "edge", "vertex")

#: Tolerancia relativa de área/longitud (±0.5 %).
REL_MEASURE_TOL = 0.005
#: Tolerancia angular de normales (grados).
NORMAL_TOL_DEG = 2.0
#: Tolerancia absoluta de puntos (mm).
POINT_TOL = 1e-6
#: Tolerancia para considerar dos firmas geométricamente idénticas.
EXACT_TOL = 1e-9
#: Diferencia máxima entre el mejor y el segundo candidato para no ser empate.
AMBIGUITY_TOL = 1e-6
#: Área mínima (fracción de la original) para que un fragmento sea dominante.
DOMINANT_FRACTION = 0.5

_KIND_CODES = {"face": "f", "edge": "e", "vertex": "v"}
_CODE_KINDS = {"f": "face", "e": "edge", "v": "vertex"}

__all__ = ["KINDS", "Ref", "TopoId", "Signature"]


# ------------------------------------------------------------ referencia ---


@dataclass(frozen=True)
class Ref:
    """Referencia estable a una sub-forma de una feature (contrato compartido)."""

    feature_id: str
    topo_id: str
    kind: str = "face"

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(
                "kind inválido %r (use 'face', 'edge' o 'vertex')" % (self.kind,)
            )

    def to_dict(self):
        """Representación serializable (dict con las tres claves del contrato)."""
        return {
            "feature_id": self.feature_id,
            "topo_id": self.topo_id,
            "kind": self.kind,
        }

    @classmethod
    def from_dict(cls, data):
        """Reconstruye la referencia desde un dict."""
        return cls(
            feature_id=data["feature_id"],
            topo_id=data["topo_id"],
            kind=data.get("kind", "face"),
        )


# --------------------------------------------------------------- firma -----


@dataclass(frozen=True)
class Signature:
    """Firma geométrica de una sub-forma (lo que la identifica sin memoria)."""

    kind: str
    form: str
    measure: float
    normal: Optional[Tuple[float, float, float]]
    centroid: Tuple[float, float, float]
    bbox: Tuple[float, float, float, float, float, float]
    adjacency: str
    endpoints: Optional[Tuple[Tuple[float, ...], Tuple[float, ...]]] = None

    def key(self):
        """Clave canónica ordenable (para claves de shape y desempates)."""
        return (
            self.kind,
            self.form,
            round(self.measure, 6),
            _rounded(self.centroid),
            _rounded(self.bbox),
            self.adjacency,
        )


def _rounded(point, digits=6):
    return tuple(round(float(value), digits) for value in point)


def _measure_close(a, b, rel=REL_MEASURE_TOL):
    scale = max(abs(float(a)), abs(float(b)), 1e-12)
    return abs(float(a) - float(b)) <= rel * scale


def _normal_compatible(a, b, tol_deg=NORMAL_TOL_DEG):
    if a is None or b is None:
        return a is None and b is None
    return angle_between_deg(a, b) <= tol_deg


def _form_compatible(a, b):
    """Mismo tipo de superficie/curva (plano, cilindro, línea, círculo, ...)."""
    return a.form == b.form


def _signatures_identical(a, b):
    if a.kind != b.kind or a.form != b.form:
        return False
    if not _measure_close(a.measure, b.measure, EXACT_TOL):
        return False
    if point_distance(a.centroid, b.centroid) > 1e-7:
        return False
    if not _normal_compatible(a.normal, b.normal, 1e-6):
        return False
    for got, want in zip(a.bbox, b.bbox):
        if abs(got - want) > 1e-7:
            return False
    if a.endpoints is not None or b.endpoints is not None:
        if a.endpoints is None or b.endpoints is None:
            return False
        for pa, pb in zip(a.endpoints, b.endpoints):
            if point_distance(pa, pb) > 1e-7:
                return False
    return True


def _signature_compatible(original, candidate):
    """Firma compatible: mismo tipo, medida ±0.5 % y normal ≤ 2°."""
    if original.kind != candidate.kind:
        return False
    if not _form_compatible(original, candidate):
        return False
    if not _measure_close(original.measure, candidate.measure):
        return False
    return _normal_compatible(original.normal, candidate.normal)


def _signature_distance(original, candidate):
    """Distancia de firma: medida relativa + ángulo + centroide."""
    measure_scale = max(abs(original.measure), 1e-12)
    rel_measure = abs(candidate.measure - original.measure) / measure_scale
    if original.normal is not None and candidate.normal is not None:
        angle = angle_between_deg(original.normal, candidate.normal) / NORMAL_TOL_DEG
    else:
        angle = 0.0
    offset = point_distance(original.centroid, candidate.centroid)
    return rel_measure + 0.01 * angle + 0.001 * offset


def _is_subshape_of(candidate, original):
    """True si la firma `candidate` es un fragmento contenido en `original`."""
    if candidate.kind != "face" or original.kind != "face":
        return False
    if not _form_compatible(original, candidate):
        return False
    if not _normal_compatible(original.normal, candidate.normal):
        return False
    if candidate.measure > original.measure * (1.0 + EXACT_TOL):
        return False
    if not bbox_contains(original.bbox, candidate.bbox):
        return False
    return _same_plane(original, candidate)


def _contains(candidate, original):
    """True si la firma `candidate` contiene a `original` (cara fusionada)."""
    if candidate.kind != "face" or original.kind != "face":
        return False
    if not _form_compatible(original, candidate):
        return False
    if not _normal_compatible(original.normal, candidate.normal):
        return False
    if candidate.measure < original.measure * (1.0 - EXACT_TOL):
        return False
    if not bbox_contains(candidate.bbox, original.bbox):
        return False
    return _same_plane(original, candidate)


def _same_plane(a, b, tol=1e-6):
    """Mismo plano de superficie: el centroide de una cae en el plano de la otra."""
    if a.normal is None or b.normal is None:
        return True
    delta = tuple(float(x) - float(y) for x, y in zip(b.centroid, a.centroid))
    distance = abs(
        a.normal[0] * delta[0] + a.normal[1] * delta[1] + a.normal[2] * delta[2]
    )
    return distance <= tol


def _same_endpoints(a, b, tol=POINT_TOL):
    if a.endpoints is None or b.endpoints is None:
        return False
    (a0, a1), (b0, b1) = a.endpoints, b.endpoints
    direct = point_distance(a0, b0) <= tol and point_distance(a1, b1) <= tol
    swapped = point_distance(a0, b1) <= tol and point_distance(a1, b0) <= tol
    return direct or swapped


# -------------------------------------------------- recolección de firmas ---


def _collect(shape):
    """Recolecta (sub-forma, firma) por kind en orden canónico."""
    adjacency = _adjacency(shape)
    collected = {}
    for kind in KINDS:
        subshapes = unique_subshapes(shape, kind)
        items = []
        for index, subshape in enumerate(subshapes):
            items.append((subshape, _build_signature(kind, subshape, adjacency[kind][index])))
        collected[kind] = items
    return collected


def _build_signature(kind, subshape, adjacency):
    try:
        if kind == "face":
            return Signature(
                kind="face",
                form=surface_form(subshape),
                measure=face_area(subshape),
                normal=face_normal(subshape),
                centroid=face_centroid(subshape),
                bbox=shape_bbox(subshape),
                adjacency=adjacency,
            )
        if kind == "edge":
            return Signature(
                kind="edge",
                form=curve_form(subshape),
                measure=edge_length(subshape),
                normal=None,
                centroid=edge_centroid(subshape),
                bbox=shape_bbox(subshape),
                adjacency=adjacency,
                endpoints=edge_endpoints(subshape),
            )
        point = vertex_point(subshape)
        return Signature(
            kind="vertex",
            form="point",
            measure=0.0,
            normal=None,
            centroid=point,
            bbox=(point[0], point[1], point[2], point[0], point[1], point[2]),
            adjacency=adjacency,
        )
    except Exception:
        # Sub-forma degenerada: firma mínima estable (nunca aborta el registro).
        safe_point = (0.0, 0.0, 0.0)
        return Signature(
            kind=kind,
            form="unknown",
            measure=0.0,
            normal=None,
            centroid=safe_point,
            bbox=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            adjacency=adjacency,
        )


def _hash_tokens(tokens):
    text = "|".join(tokens)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def _adjacency(shape):
    """Hash de adyacencia por sub-forma (qué la toca y de qué tipo es)."""
    faces = unique_subshapes(shape, "face")
    edges = unique_subshapes(shape, "edge")
    vertices = unique_subshapes(shape, "vertex")

    def edge_forms(subshapes):
        forms = []
        for subshape in subshapes:
            try:
                forms.append(curve_form(subshape))
            except Exception:
                forms.append("unknown")
        return forms

    def edge_lengths(subshapes):
        lengths = []
        for subshape in subshapes:
            try:
                lengths.append(edge_length(subshape))
            except Exception:
                lengths.append(0.0)
        return lengths

    def face_forms(subshapes):
        forms = []
        for subshape in subshapes:
            try:
                forms.append(surface_form(subshape))
            except Exception:
                forms.append("unknown")
        return forms

    def index_of(subshape, pool):
        for position, other in enumerate(pool):
            if subshape.IsSame(other):
                return position
        return -1

    face_edges = [[] for _ in faces]
    edge_faces = [[] for _ in edges]
    for face_index, face in enumerate(faces):
        for edge in unique_subshapes(face, "edge", canonical=False):
            edge_index = index_of(edge, edges)
            if edge_index < 0:
                continue
            if edge_index not in face_edges[face_index]:
                face_edges[face_index].append(edge_index)
            if face_index not in edge_faces[edge_index]:
                edge_faces[edge_index].append(face_index)

    vertex_points = []
    for vertex in vertices:
        try:
            vertex_points.append(vertex_point(vertex))
        except Exception:
            vertex_points.append((0.0, 0.0, 0.0))

    def vertex_index(point):
        for position, other in enumerate(vertex_points):
            if point_distance(point, other) <= POINT_TOL:
                return position
        return -1

    vertex_edges = [[] for _ in vertices]
    for edge_index, edge in enumerate(edges):
        try:
            start, end = edge_endpoints(edge)
        except Exception:
            continue
        for point in (start, end):
            position = vertex_index(point)
            if position >= 0 and edge_index not in vertex_edges[position]:
                vertex_edges[position].append(edge_index)

    e_forms = edge_forms(edges)
    e_lengths = edge_lengths(edges)
    f_forms = face_forms(faces)

    face_adjacency = []
    for face_index in range(len(faces)):
        tokens = []
        for edge_index in face_edges[face_index]:
            neighbours = sorted(
                f_forms[other] for other in edge_faces[edge_index] if other != face_index
            )
            tokens.append(
                "%s:%.4f:%s" % (e_forms[edge_index], e_lengths[edge_index], ",".join(neighbours))
            )
        tokens.sort()
        face_adjacency.append(_hash_tokens(tokens))

    edge_adjacency = []
    for edge_index in range(len(edges)):
        neighbours = sorted(f_forms[other] for other in edge_faces[edge_index])
        edge_adjacency.append(
            _hash_tokens(neighbours + ["n=%d" % len(neighbours), e_forms[edge_index]])
        )

    vertex_adjacency = []
    for vertex_index_ in range(len(vertices)):
        tokens = sorted(e_forms[other] for other in vertex_edges[vertex_index_])
        vertex_adjacency.append(_hash_tokens(tokens))

    return {"face": face_adjacency, "edge": edge_adjacency, "vertex": vertex_adjacency}


def _key_of(collected):
    """Clave geométrica canónica del shape (independiente de la memoria)."""
    tokens = []
    for kind in KINDS:
        for _subshape, signature in collected[kind]:
            tokens.append("%s:%s:%.6f:%s:%s:%s" % (
                kind,
                signature.form,
                signature.measure,
                ",".join("%.6f" % value for value in signature.centroid),
                ",".join("%.6f" % value for value in signature.bbox),
                signature.adjacency,
            ))
    return hashlib.sha1("\n".join(tokens).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------- registro interno --


@dataclass
class _Entry:
    topo_id: str
    kind: str
    provenance: Tuple[str, str, int]
    signature: Signature
    subshape: Any


@dataclass
class _Registration:
    feature_id: str
    shape: Any
    shape_key: str
    entries: Dict[str, List[_Entry]]
    order: int


@dataclass
class _Record:
    kind: str
    provenance: Tuple[str, str, int]
    signature: Signature


class TopoId(object):
    """Emisor y resolvedor de ids persistentes de sub-formas (ver docstring del módulo)."""

    def __init__(self):
        self._records = {}  # (feature_id, topo_id) -> _Record
        self._by_topo_id = {}  # topo_id -> _Record (respaldo si feature_id no coincide)
        self._shapes = {}  # shape_key -> _Registration
        self._current = None  # _Registration vigente
        self._order = 0

    # -------------------------------------------------------- registro ----

    def register(self, shape, feature_id, operation="body"):
        """Numera las sub-formas de `shape` y las registra bajo `feature_id`."""
        feature_id = str(feature_id)
        operation = str(operation)
        previous = self._current
        collected = _collect(shape)
        shape_key = _key_of(collected)

        proposals = {}
        claimed = {}  # (kind, provenance) -> count, para desambiguar fragmentos
        for kind in KINDS:
            entries = collected[kind]
            previous_entries = (
                previous.entries.get(kind, []) if previous is not None else []
            )
            used_indices = set()
            provenances = []
            for _subshape, signature in entries:
                provenance = None
                if previous_entries:
                    provenance = self._inherit(kind, signature, previous_entries)
                if provenance is not None:
                    used_indices.add(provenance[2])
                provenances.append(provenance)
            fresh_index = 0
            for position, (_subshape, signature) in enumerate(entries):
                provenance = provenances[position]
                if provenance is None:
                    while fresh_index in used_indices:
                        fresh_index += 1
                    provenance = (feature_id, operation, fresh_index)
                    used_indices.add(fresh_index)
                    provenances[position] = provenance
                key = (kind, provenance)
                claimed[key] = claimed.get(key, 0) + 1
            proposals[kind] = provenances

        entries_by_kind = {}
        totals = dict(claimed)
        seen = {}
        for kind in KINDS:
            built = []
            for position, (subshape, signature) in enumerate(collected[kind]):
                provenance = proposals[kind][position]
                key = (kind, provenance)
                total = totals.get(key, 1)
                path = (kind, provenance)
                seen[path] = seen.get(path, 0) + 1
                topo_id = _format_id(provenance, kind, seen[path] if total > 1 else None)
                entry = _Entry(
                    topo_id=topo_id,
                    kind=kind,
                    provenance=provenance,
                    signature=signature,
                    subshape=subshape,
                )
                built.append(entry)
                record = _Record(kind=kind, provenance=provenance, signature=signature)
                self._records[(provenance[0], topo_id)] = record
                self._by_topo_id[topo_id] = record
            entries_by_kind[kind] = built

        self._order += 1
        registration = _Registration(
            feature_id=feature_id,
            shape=shape,
            shape_key=shape_key,
            entries=entries_by_kind,
            order=self._order,
        )
        self._shapes[shape_key] = registration
        self._current = registration
        return None

    def _inherit(self, kind, signature, previous_entries):
        """Procedencia heredada de la registración anterior, o None si es nueva."""
        for entry in previous_entries:
            if _signatures_identical(entry.signature, signature):
                return entry.provenance
        if kind == "face":
            containers = [
                entry
                for entry in previous_entries
                if _is_subshape_of(signature, entry.signature)
            ]
            if containers:
                containers.sort(key=lambda e: (-e.signature.measure, e.provenance))
                return containers[0].provenance
            contained = [
                entry
                for entry in previous_entries
                if _contains(signature, entry.signature)
            ]
            if contained:
                contained.sort(key=lambda e: (-e.signature.measure, e.provenance))
                return contained[0].provenance
        if kind == "edge":
            same = [
                entry
                for entry in previous_entries
                if entry.signature.form == signature.form
                and _same_endpoints(entry.signature, signature)
            ]
            if same:
                same.sort(
                    key=lambda e: (
                        abs(e.signature.measure - signature.measure),
                        e.provenance,
                    )
                )
                return same[0].provenance
        if kind == "vertex":
            same = [
                entry
                for entry in previous_entries
                if point_distance(entry.signature.centroid, signature.centroid) <= POINT_TOL
            ]
            if same:
                same.sort(key=lambda e: e.provenance)
                return same[0].provenance
        return None

    # ----------------------------------------------------------- ids -----

    def ids_of(self, shape, kind):
        """Ids de las sub-formas de `shape` de tipo `kind`, en orden canónico."""
        if kind not in KINDS:
            raise ValueError("kind inválido: %r" % (kind,))
        collected = _collect(shape)
        shape_key = _key_of(collected)
        registration = self._shapes.get(shape_key)
        if registration is not None:
            return [entry.topo_id for entry in registration.entries.get(kind, [])]
        # Forma no registrada: ids sintéticos deterministas derivados de la firma.
        synthetic = []
        for index, (_subshape, signature) in enumerate(collected[kind]):
            token = _hash_tokens(
                ["%s:%s:%.6f" % (kind, signature.form, signature.measure)]
            )
            synthetic.append("anon:%s:%s%d:%s" % (shape_key[:8], _KIND_CODES[kind], index, token[:8]))
        return synthetic

    # ------------------------------------------------------- resolución ---

    def resolve(self, feature_id, topo_id):
        """Devuelve la sub-forma física referenciada o lanza `BrokenReference`.

        Busca en la geometría vigente (el último shape registrado). Si la
        sub-forma no existe o la coincidencia es ambigua, lanza
        `BrokenReference`: nunca devuelve una geometría vieja ni parecida.
        """
        record = self._lookup(feature_id, topo_id)
        if record is None:
            raise BrokenReference(
                feature_id, topo_id, kind=_kind_of_id(topo_id), reason="not_found"
            )
        current = self._current
        if current is not None:
            entries = current.entries.get(record.kind, [])
            subshape = self._resolve_in(feature_id, topo_id, record, entries)
            if subshape is not None:
                return subshape
        raise BrokenReference(feature_id, topo_id, kind=record.kind, reason="not_found")

    def _lookup(self, feature_id, topo_id):
        record = self._records.get((feature_id, topo_id))
        if record is not None:
            return record
        return self._by_topo_id.get(topo_id)

    def _resolve_in(self, feature_id, topo_id, record, entries):
        original = record.signature

        def broken(reason):
            raise BrokenReference(feature_id, topo_id, kind=record.kind, reason=reason)

        # (a) proveniencia exacta con firma compatible.
        exact = [
            entry
            for entry in entries
            if entry.provenance == record.provenance
            and _signature_compatible(original, entry.signature)
        ]
        if len(exact) == 1:
            return exact[0].subshape
        if len(exact) > 1:
            broken("ambiguous")

        # (b) firma geométrica dentro de tolerancia; menor distancia gana.
        candidates = [
            entry
            for entry in entries
            if entry.kind == record.kind
            and _form_compatible(original, entry.signature)
            and _measure_close(original.measure, entry.signature.measure)
            and _normal_compatible(original.normal, entry.signature.normal)
        ]
        if candidates:
            scored = sorted(
                ((_signature_distance(original, entry.signature), position, entry)
                 for position, entry in enumerate(candidates)),
                key=lambda item: (item[0], item[1]),
            )
            best_distance, _position, best = scored[0]
            if len(scored) == 1 or (scored[1][0] - best_distance) > AMBIGUITY_TOL:
                return best.subshape
            broken("ambiguous")

        if record.kind == "face":
            # (c) partición: fragmentos de la misma procedencia que cubren la firma.
            fragments = [
                entry
                for entry in entries
                if entry.provenance == record.provenance
                and _form_compatible(original, entry.signature)
            ]
            if fragments and _covers(original, fragments):
                dominant = [
                    entry
                    for entry in fragments
                    if entry.signature.measure
                    >= DOMINANT_FRACTION * original.measure - EXACT_TOL
                ]
                if len(dominant) == 1:
                    return dominant[0].subshape
                broken("ambiguous")

            # (d) fusión: una cara que contiene a la original.
            merged = [
                entry for entry in entries if _contains(entry.signature, original)
            ]
            if merged:
                merged.sort(key=lambda e: (e.signature.measure, e.provenance))
                if len(merged) > 1 and _measure_close(
                    merged[0].signature.measure, merged[1].signature.measure, EXACT_TOL
                ):
                    broken("ambiguous")
                return merged[0].subshape

        if record.kind == "edge":
            # (e) arista reindexada: mismos extremos y mismo tipo de curva.
            tolerance = max(POINT_TOL, REL_MEASURE_TOL * max(original.measure, 1e-9))
            same_edge = [
                entry
                for entry in entries
                if entry.signature.form == original.form
                and _same_endpoints(original, entry.signature, tolerance)
            ]
            if len(same_edge) == 1:
                return same_edge[0].subshape
            if len(same_edge) > 1:
                same_edge.sort(
                    key=lambda e: abs(e.signature.measure - original.measure)
                )
                if abs(same_edge[0].signature.measure - same_edge[1].signature.measure) > AMBIGUITY_TOL:
                    return same_edge[0].subshape
                broken("ambiguous")
        return None


# ------------------------------------------------------------- utilidades --


def _covers(original, fragments):
    """True si los fragmentos cubren el área/longitud original dentro de ±0.5 %."""
    total = sum(entry.signature.measure for entry in fragments)
    return _measure_close(total, original.measure)


def _format_id(provenance, kind, fragment):
    owner, operation, index = provenance
    text = "%s:%s:%s%d" % (owner, operation, _KIND_CODES[kind], int(index))
    if fragment is not None:
        text += "#%d" % int(fragment)
    return text


def _kind_of_id(topo_id):
    """Deduce el kind desde el propio id (`...:f3`, `...:e7`, `...:v2`)."""
    text = str(topo_id)
    if ":" in text:
        tail = text.rsplit(":", 1)[-1].split("#", 1)[0]
        if tail and tail[0] in _CODE_KINDS:
            return _CODE_KINDS[tail[0]]
    return "face"
