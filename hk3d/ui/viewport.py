# -*- coding: utf-8 -*-
"""Viewport 3D de HK3D (M4: S2 y S6).

Renderiza la geometría del documento con PyVista/VTK a partir de
`kernel.tessellate(shape, topo=document_topo(doc))` y mantiene el **mapa
triángulo → `(feature_id, topo_id)`** producido al teselar: la clave del mapa es
la geometría del triángulo (sus tres vértices cuantizados a 1e-6 mm y ordenados
canónicamente), nunca el índice del triángulo en la malla.

Cómo se obtiene el `feature_id` dueño de un `topo_id` (verificado contra
`hk3d/core/topo_id.py::_format_id`): el id tiene la forma
`<uuid de la feature>:<operación>:<kind><índice>[#<fragmento>]`, por ejemplo
`0b99f0a5-...:extrude:f3`; el dueño es el texto anterior al primer `:` (ver
`owner_feature_id`). Los ids sintéticos (`anon:...`) no tienen dueño y caen al
`feature_id` de la feature cuyas sub-formas se teselaron.

Servicios que expone `Viewport` (clase sin Qt, usable headless):

- **cámara y proyección**: `reset_camera()`, `set_camera(...)`,
  `project(point) -> (x, y)` en píxeles (origen arriba-izquierda, y hacia
  abajo, igual que el evento de mouse de Qt).
- **picking (S2)**: `pick(x, y, kind="face"|"edge"|"vertex") -> Ref | None`.
  Cara: rayo contra la malla teselada (Möller–Trumbore) → triángulo →
  `triangle_map()` → `Ref(kind="face", feature_id=..., topo_id=...)`. Arista y
  vértice: sub-formas proyectadas a píxeles dentro de `pick_tolerance`.
  Fondo → `None`. No usa ventana, GPU ni GPU-picking: funciona con
  `QT_QPA_PLATFORM=offscreen`.
- **medir (S6)**: `measure_distance(ref_a, ref_b)` en mm (distancia mínima
  exacta de OCCT) y `measure_angle(ref_a, ref_b)` en grados (entre normales de
  dos caras planas).
- **sección (S6)**: `section(origin, normal) -> SectionResult` (contornos
  cerrados y área exacta; es estado de vista, no toca el documento) y
  `clear_section()`.
- **explosión (S6)**: `set_explode(factor) -> dict`, `explode_offsets()`:
  desplazamientos solo de estado de vista; con un único cuerpo no desplaza
  nada; `doc.to_dict()` no cambia.
- **render**: `body_meshes()`, `edges_polydata()`, `render_to_image(...)`
  (Plotter off-screen de PyVista).

`ViewportWidget` (QWidget) embebe el viewport en un QMainWindow: mantiene el
`viewport`, dibuja la última imagen renderizada y traduce el clic en
`pick_at(x, y)` → señal `refPicked`. No abre ninguna ventana de VTK: renderiza
con `Plotter(off_screen=True)` y pinta la imagen con `QPainter`, así que
funciona con `QT_QPA_PLATFORM=offscreen`.

Depende de: `hk3d/core/{model,graph,topo_id,errors}.py`,
`hk3d/features/base.py` (registro de features y `document_topo`),
`hk3d/kernel/{occ,shapes}.py`, OCP (sección y distancia exactas), numpy,
PyVista/VTK y PySide6.
"""

import math
import time
from dataclasses import dataclass, field
from typing import List, Tuple

import numpy as np

from ..core.topo_id import Ref
from ..features.base import document_topo, is_geometry
from ..kernel.occ import OccBackend
from ..kernel.shapes import (
    angle_between_deg,
    edge_curve_points,
    edge_endpoints,
    face_area,
    face_normal,
    normalize,
    point_distance,
    shape_bbox,
    unique_subshapes,
    vertex_point,
)

#: Planos de origen para alinear la vista desde el widget (mismos datos que app.PLANOS).
PLANOS_DEFAULT = {
    "XY": {"name": "XY", "origin": [0.0, 0.0, 0.0], "normal": [0.0, 0.0, 1.0], "x_axis": [1.0, 0.0, 0.0]},
    "XZ": {"name": "XZ", "origin": [0.0, 0.0, 0.0], "normal": [0.0, 1.0, 0.0], "x_axis": [1.0, 0.0, 0.0]},
    "YZ": {"name": "YZ", "origin": [0.0, 0.0, 0.0], "normal": [1.0, 0.0, 0.0], "x_axis": [0.0, 1.0, 0.0]},
}

__all__ = [
    "DEFAULT_HEIGHT",
    "DEFAULT_WIDTH",
    "PICK_TOLERANCE_PX",
    "SectionResult",
    "Viewport",
    "ViewportWidget",
    "distance_between_shapes",
    "measure_angle_shapes",
    "owner_feature_id",
]

#: Tamaño por defecto del viewport en píxeles.
DEFAULT_WIDTH = 800
DEFAULT_HEIGHT = 600
#: Tolerancia de picking de aristas/vértices en píxeles.
PICK_TOLERANCE_PX = 10.0
#: Puntos de muestreo por arista (para proyectar aristas y contornos de sección).
CURVE_SAMPLES = 9
#: Tolerancia de coincidencia de extremos al armar contornos (mm).
LOOP_TOL_MM = 1e-6


# ------------------------------------------------------------- auxiliares ---


def owner_feature_id(topo_id, default=None):
    """`feature_id` dueño de un `topo_id` (prefijo anterior al primer `:`).

    `hk3d/core/topo_id.py::_format_id` emite `<uuid>:<operación>:<kind><índice>`,
    así que el uuid de la feature que creó la sub-forma es el primer segmento.
    Los ids sintéticos (`anon:...`) o sin `:` devuelven `default`.
    """
    text = str(topo_id or "")
    if ":" in text:
        head = text.split(":", 1)[0]
        if head and head != "anon":
            return head
    return default


def _triangle_key(points):
    """Clave canónica de un triángulo: sus 3 vértices cuantizados y ordenados."""
    return tuple(
        sorted(
            (round(float(p[0]), 6), round(float(p[1]), 6), round(float(p[2]), 6))
            for p in points
        )
    )


def _cross(a, b):
    return (
        float(a[1]) * float(b[2]) - float(a[2]) * float(b[1]),
        float(a[2]) * float(b[0]) - float(a[0]) * float(b[2]),
        float(a[0]) * float(b[1]) - float(a[1]) * float(b[0]),
    )


def _dot(a, b):
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def _sub(a, b):
    return (float(a[0]) - float(b[0]), float(a[1]) - float(b[1]), float(a[2]) - float(b[2]))


def _add(a, b):
    return (float(a[0]) + float(b[0]), float(a[1]) + float(b[1]), float(a[2]) + float(b[2]))


def _scale(a, factor):
    return (float(a[0]) * factor, float(a[1]) * factor, float(a[2]) * factor)


def _rotate_about(vec, axis, angle):
    """Rota `vec` alrededor de `axis` (unitario) un `angle` en radianes (Rodrigues)."""
    coseno = math.cos(angle)
    seno = math.sin(angle)
    proyeccion = _dot(axis, vec)
    cruz = _cross(axis, vec)
    return tuple(
        float(vec[i]) * coseno + cruz[i] * seno + axis[i] * proyeccion * (1.0 - coseno)
        for i in range(3)
    )


def _point_plane_basis(normal):
    """Base 2D (u, v) del plano de normal `normal` (mm)."""
    n = normalize(normal)
    helper = (0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = normalize(_cross(helper, n))
    v = _cross(n, u)
    return n, u, v


def _point_in_polygon(point, polygon):
    """True si `point` (2D) está dentro del polígono cerrado `polygon` (2D)."""
    inside = False
    count = len(polygon)
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        crosses = (y1 > point[1]) != (y2 > point[1])
        if not crosses:
            continue
        if y2 == y1:
            continue
        x_cut = x1 + (point[1] - y1) * (x2 - x1) / (y2 - y1)
        if point[0] < x_cut:
            inside = not inside
    return inside


# --------------------------------------------------------------- medidas ---


def distance_between_shapes(shape_a, shape_b):
    """Distancia mínima exacta entre dos formas (mm), vía `BRepExtrema`."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    solver = BRepExtrema_DistShapeShape(shape_a, shape_b)
    solver.Perform()
    if not solver.IsDone():
        raise ValueError("no se pudo medir la distancia entre las sub-formas")
    return float(solver.Value())


def measure_angle_shapes(shape_a, shape_b):
    """Ángulo en grados entre las normales de dos caras planas."""
    normal_a = face_normal(shape_a)
    normal_b = face_normal(shape_b)
    if normal_a is None or normal_b is None:
        raise ValueError("el ángulo solo se mide entre caras planas")
    return angle_between_deg(normal_a, normal_b)


# -------------------------------------------------------------- sección ----


@dataclass
class SectionResult:
    """Resultado de una sección plana (estado de vista, no modifica el documento).

    `loops`: contornos como polilíneas de puntos (mm); si el contorno es
    cerrado, el último punto repite el primero.
    `areas`: área exacta de cada contorno (mm², magnitud).
    `area`: área neta de la sección (mm²): contornos exteriores menos huecos
    (paridad de anidamiento).
    `closed`: True si hay al menos un contorno y todos son cerrados.
    """

    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    normal: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    loops: List[List[Tuple[float, float, float]]] = field(default_factory=list)
    areas: List[float] = field(default_factory=list)
    area: float = 0.0
    closed: bool = False


def _section_edges(shape, origin, normal):
    """Aristas donde el plano (origin, normal) corta `shape`."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

    bbox = shape_bbox(shape)
    span = max(bbox[3] - bbox[0], bbox[4] - bbox[1], bbox[5] - bbox[2], 1.0)
    size = span * 4.0 + 100.0
    plane = BRepBuilderAPI_MakeFace(
        gp_Pln(gp_Pnt(float(origin[0]), float(origin[1]), float(origin[2])),
               gp_Dir(float(normal[0]), float(normal[1]), float(normal[2]))),
        -size,
        size,
        -size,
        size,
    ).Face()
    cutter = BRepAlgoAPI_Section(shape, plane)
    cutter.Build()
    if not cutter.IsDone():
        raise ValueError("la sección con el plano no terminó")
    return unique_subshapes(cutter.Shape(), "edge")


def _assemble_loops(edges, tol=LOOP_TOL_MM):
    """Agrupa aristas de sección en cadenas: lista de `(aristas, cerrada)`."""
    remaining = list(edges)
    chains = []
    while remaining:
        first = remaining.pop(0)
        start, end = edge_endpoints(first)
        chain = [first]
        chain_end = end
        closed = point_distance(start, end) <= tol
        while not closed:
            match = None
            for index, candidate in enumerate(remaining):
                head, tail = edge_endpoints(candidate)
                if point_distance(head, chain_end) <= tol:
                    match = (index, candidate, tail)
                    break
                if point_distance(tail, chain_end) <= tol:
                    match = (index, candidate, head)
                    break
            if match is None:
                break
            index, candidate, new_end = match
            remaining.pop(index)
            chain.append(candidate)
            chain_end = new_end
            if point_distance(chain_end, start) <= tol:
                closed = True
        chains.append((chain, closed))
    return chains


def _polyline_from_chain(chain, closed, fractions, tol=LOOP_TOL_MM):
    """Polilínea de puntos (mm) que recorre las aristas de una cadena."""
    points = []
    for edge in chain:
        samples = list(edge_curve_points(edge, fractions))
        if not points:
            points.extend(samples)
            continue
        if point_distance(points[-1], samples[-1]) < point_distance(points[-1], samples[0]):
            samples = list(reversed(samples))
        if point_distance(points[-1], samples[0]) <= tol:
            samples = samples[1:]
        points.extend(samples)
    if closed and points:
        if point_distance(points[0], points[-1]) <= tol:
            points[-1] = points[0]
        else:
            points.append(points[0])
    return points


def _chain_face_area(chain):
    """Área exacta (mm²) de la cara encerrada por las aristas de la cadena."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire

    wire = BRepBuilderAPI_MakeWire()
    for edge in chain:
        wire.Add(edge)
    if not wire.IsDone():
        return 0.0
    maker = BRepBuilderAPI_MakeFace(wire.Wire())
    if not maker.IsDone():
        return 0.0
    return face_area(maker.Face())


def _section_shape(shape, origin, normal):
    """Contornos `(loops, areas, closed)` de la sección de un shape."""
    fractions = tuple(
        float(index) / float(CURVE_SAMPLES - 1) for index in range(CURVE_SAMPLES)
    )
    edges = _section_edges(shape, origin, normal)
    if not edges:
        return [], [], False
    chains = _assemble_loops(edges)
    loops = []
    magnitudes = []
    closed_flags = []
    for chain, closed in chains:
        polyline = _polyline_from_chain(chain, closed, fractions)
        if len(polyline) < 3:
            continue
        loops.append(polyline)
        magnitudes.append(_chain_face_area(chain) if closed else 0.0)
        closed_flags.append(closed)
    if not loops:
        return [], [], False
    return loops, magnitudes, all(closed_flags)


# ---------------------------------------------------------------- cámara ---


class Viewport(object):
    """Viewport 3D del documento (ver docstring del módulo).

    Construye la escena con `recompute(doc, kernel)` y solo renderiza los
    **cuerpos terminales** (features con geometría que ninguna otra feature con
    geometría referencia como input): así una feature que modifica un cuerpo
    (fillet, shell, ...) no se dibuja dos veces.
    """

    def __init__(self, doc, kernel=None, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT):
        self.doc = doc
        self.kernel = kernel if kernel is not None else OccBackend()
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.pick_tolerance = float(PICK_TOLERANCE_PX)
        self._explode_factor = 0.0
        self._offsets = {}
        self._section = None
        self._plane_markers = False
        self._parallel_scale = 100.0
        self._position = (0.0, 0.0, 1000.0)
        self._focal_point = (0.0, 0.0, 0.0)
        self._up = (0.0, 0.0, 1.0)
        self._shapes = {}
        self._bodies = []
        self._current_feature = None
        self._triangle_map = {}
        self._tri_keys = []
        self._tri_refs = []
        self._tri_body_fids = []
        self._tri_points = np.zeros((0, 3, 3), dtype=float)
        self._edges = []  # [(puntos np (N,3), Ref, feature_id)]
        self._vertices = []  # [(punto, Ref, feature_id)]
        self._refs = {"face": [], "edge": [], "vertex": []}
        self._build()

    # ------------------------------------------------------ construcción ---

    def _build(self):
        """Recomputa el documento y reconstruye la escena (malla, aristas, vértices)."""
        from ..core.graph import recompute, topo_order

        report = recompute(self.doc, self.kernel)
        order = topo_order(self.doc)

        self._shapes = {}
        for fid in order:
            result = report.get(fid)
            if result is not None and is_geometry(result.shape):
                self._shapes[fid] = result.shape

        referenced = set()
        for fid in self._shapes:
            feature = self.doc.features.get(fid)
            for ref in getattr(feature, "inputs", None) or []:
                source = getattr(ref, "feature_id", None)
                if source is None and isinstance(ref, dict):
                    source = ref.get("feature_id")
                if source is not None:
                    referenced.add(source)
        body_ids = [
            fid for fid in order if fid in self._shapes and fid not in referenced
        ]

        # El `TopoId` del documento resuelve contra el último shape registrado,
        # que tras `recompute` es la última feature con geometría en orden
        # topológico.
        self._current_feature = None
        for fid in reversed(order):
            if fid in self._shapes:
                self._current_feature = fid
                break

        topo = document_topo(self.doc)
        fractions = tuple(
            float(index) / float(CURVE_SAMPLES - 1) for index in range(CURVE_SAMPLES)
        )
        self._bodies = []
        self._triangle_map = {}
        self._tri_keys = []
        self._tri_refs = []
        self._tri_body_fids = []
        self._edges = []
        self._vertices = []
        self._refs = {"face": [], "edge": [], "vertex": []}
        triangle_points = []

        for fid in body_ids:
            shape = self._shapes[fid]
            tessellation = self.kernel.tessellate(shape, topo=topo)
            raw_vertices = list(getattr(tessellation, "vertices", None) or [])
            raw_triangles = list(getattr(tessellation, "triangles", None) or [])
            triangle_topos = list(getattr(tessellation, "triangle_topo_ids", None) or [])
            vertices = (
                np.asarray(raw_vertices, dtype=float).reshape(-1, 3)
                if raw_vertices
                else np.zeros((0, 3), dtype=float)
            )
            triangles = (
                np.asarray(raw_triangles, dtype=np.int64).reshape(-1, 3)
                if raw_triangles
                else np.zeros((0, 3), dtype=np.int64)
            )

            body_refs = []
            for index in range(triangles.shape[0]):
                corners = vertices[triangles[index]]
                topo_id = triangle_topos[index] if index < len(triangle_topos) else ""
                feature_id = owner_feature_id(topo_id, fid)
                key = _triangle_key(corners)
                ref = Ref(feature_id=feature_id, topo_id=topo_id, kind="face")
                self._triangle_map[key] = (feature_id, topo_id)
                self._tri_keys.append(key)
                self._tri_refs.append(ref)
                self._tri_body_fids.append(fid)
                body_refs.append(ref)
                triangle_points.append(np.asarray(corners, dtype=float))
            if triangle_points:
                self._tri_points = np.asarray(triangle_points, dtype=float)
            else:
                self._tri_points = np.zeros((0, 3, 3), dtype=float)

            faces = unique_subshapes(shape, "face")
            face_ids = list(topo.ids_of(shape, "face"))
            if len(face_ids) == len(faces):
                for topo_id in face_ids:
                    self._refs["face"].append(
                        Ref(
                            feature_id=owner_feature_id(topo_id, fid),
                            topo_id=topo_id,
                            kind="face",
                        )
                    )

            edges = unique_subshapes(shape, "edge")
            edge_ids = list(topo.ids_of(shape, "edge"))
            if len(edge_ids) == len(edges):
                for edge, topo_id in zip(edges, edge_ids):
                    ref = Ref(
                        feature_id=owner_feature_id(topo_id, fid),
                        topo_id=topo_id,
                        kind="edge",
                    )
                    samples = np.asarray(
                        edge_curve_points(edge, fractions), dtype=float
                    ).reshape(-1, 3)
                    self._edges.append((samples, ref, fid))
                    self._refs["edge"].append(ref)

            node_shapes = unique_subshapes(shape, "vertex")
            vertex_ids = list(topo.ids_of(shape, "vertex"))
            if len(vertex_ids) == len(node_shapes):
                for node, topo_id in zip(node_shapes, vertex_ids):
                    ref = Ref(
                        feature_id=owner_feature_id(topo_id, fid),
                        topo_id=topo_id,
                        kind="vertex",
                    )
                    self._vertices.append((vertex_point(node), ref, fid))
                    self._refs["vertex"].append(ref)

            box = shape_bbox(shape)
            centroid = (
                (box[0] + box[3]) * 0.5,
                (box[1] + box[4]) * 0.5,
                (box[2] + box[5]) * 0.5,
            )
            self._bodies.append(
                {
                    "feature_id": fid,
                    "shape": shape,
                    "vertices": vertices,
                    "triangles": triangles,
                    "refs": body_refs,
                    "bbox": box,
                    "centroid": centroid,
                }
            )

        self._offsets = self._compute_offsets()
        self.reset_camera()

    # ------------------------------------------------------------ estado ---

    def set_document(self, doc, kernel=None):
        """Cambia el documento (y opcionalmente el kernel) y reconstruye la escena."""
        self.doc = doc
        if kernel is not None:
            self.kernel = kernel
        self._section = None
        self._explode_factor = 0.0
        self._build()

    def refresh(self):
        """Recomputa el documento y reconstruye la escena (conserva la cámara)."""
        position = self._position
        focal_point = self._focal_point
        up = self._up
        parallel_scale = self._parallel_scale
        had_bodies = bool(self._bodies)
        self._build()
        if had_bodies:
            self._position = position
            self._focal_point = focal_point
            self._up = up
            self._parallel_scale = parallel_scale

    def set_size(self, width, height):
        """Actualiza el tamaño del viewport en píxeles (aspecto de la proyección)."""
        self.width = max(1, int(width))
        self.height = max(1, int(height))

    @property
    def bodies(self):
        """`feature_id` de los cuerpos terminales dibujados, en orden topológico."""
        return [body["feature_id"] for body in self._bodies]

    # ------------------------------------------------------------ cámara ---

    def set_camera(
        self,
        position=None,
        focal_point=None,
        up=None,
        parallel_scale=None,
    ):
        """Fija la cámara ortográfica (posición, punto focal, arriba y escala)."""
        if position is not None:
            self._position = tuple(float(v) for v in position)
        if focal_point is not None:
            self._focal_point = tuple(float(v) for v in focal_point)
        if up is not None:
            self._up = tuple(float(v) for v in up)
        if parallel_scale is not None:
            scale = float(parallel_scale)
            if not (scale > 0.0):
                raise ValueError("parallel_scale debe ser positivo")
            self._parallel_scale = scale

    def reset_camera(self):
        """Cámara isométrica por defecto que encuadra toda la geometría."""
        if self._bodies:
            boxes = [body["bbox"] for body in self._bodies]
            xmin = min(box[0] for box in boxes)
            ymin = min(box[1] for box in boxes)
            zmin = min(box[2] for box in boxes)
            xmax = max(box[3] for box in boxes)
            ymax = max(box[4] for box in boxes)
            zmax = max(box[5] for box in boxes)
        else:
            xmin = ymin = zmin = -50.0
            xmax = ymax = zmax = 50.0
        center = ((xmin + xmax) * 0.5, (ymin + ymax) * 0.5, (zmin + zmax) * 0.5)
        diagonal = math.sqrt(
            (xmax - xmin) ** 2 + (ymax - ymin) ** 2 + (zmax - zmin) ** 2
        )
        radius = max(diagonal * 0.5, 1.0)
        direction = normalize((1.0, 1.0, 1.0))
        self._focal_point = center
        self._position = _add(center, _scale(direction, radius * 3.0 + 1.0))
        self._up = (0.0, 0.0, 1.0)
        self._fit_parallel_scale()

    # ------------------------------------------ planos de croquis (M13) --

    #: Semilado (mm) del cuadrado con que se muestra cada plano de origen.
    PLANE_MARKER_HALF = 25.0
    #: (nombre, normal saliente) de las 6 caras del cubo de vistas.
    CUBE_FACES = (
        ("superior", (0.0, 0.0, 1.0)),
        ("inferior", (0.0, 0.0, -1.0)),
        ("frontal", (0.0, -1.0, 0.0)),
        ("posterior", (0.0, 1.0, 0.0)),
        ("derecha", (1.0, 0.0, 0.0)),
        ("izquierda", (-1.0, 0.0, 0.0)),
    )
    #: (margen, tamaño) en píxeles del cubo de vistas en la esquina superior derecha.
    CUBE_MARGIN_PX = 12.0
    CUBE_SIZE_PX = 104.0
    #: Lado (px) del hotspot de esquina del cubo (clic → vista isométrica).
    CUBE_CORNER_PX = 11.0
    #: Lado (px) del botón «casa» del cubo (clic → vista isométrica por defecto).
    CUBE_HOME_PX = 20.0
    #: Rótulo en español de cada cara del cubo (como Fusion: SUPERIOR, FRONTAL...).
    CUBE_LABELS = {
        "superior": "SUPERIOR",
        "inferior": "INFERIOR",
        "frontal": "FRONTAL",
        "posterior": "POSTERIOR",
        "derecha": "DERECHA",
        "izquierda": "IZQUIERDA",
    }
    #: Rótulo corto para caras angostas del cubo (cuando el nombre no entra).
    CUBE_SHORT_LABELS = {
        "superior": "SUP",
        "inferior": "INF",
        "frontal": "FRONT",
        "posterior": "POST",
        "derecha": "DER",
        "izquierda": "IZQ",
    }
    #: Ejes del tríada del cubo: (letra, vector, color).
    AXIS_TRIAD = (
        ("X", (1.0, 0.0, 0.0), "#d64545"),
        ("Y", (0.0, 1.0, 0.0), "#2f9e44"),
        ("Z", (0.0, 0.0, 1.0), "#1c7ed6"),
    )

    def set_plane_markers(self, active=True):
        """Muestra u oculta los cuadrantes XY/XZ/YZ para elegir plano de croquis."""
        self._plane_markers = bool(active)
        return self._plane_markers

    def plane_markers_visible(self):
        """True si los cuadrantes de plano están activos."""
        return bool(self._plane_markers)

    def _plane_quad_3d(self, name):
        h = float(self.PLANE_MARKER_HALF)
        if name == "XY":
            return [(-h, -h, 0.0), (h, -h, 0.0), (h, h, 0.0), (-h, h, 0.0)]
        if name == "XZ":
            return [(-h, 0.0, -h), (h, 0.0, -h), (h, 0.0, h), (-h, 0.0, h)]
        return [(0.0, -h, -h), (0.0, h, -h), (0.0, h, h), (0.0, -h, h)]

    def plane_markers(self):
        """Cuadrantes de los planos de origen proyectados a píxeles.

        Lista vacía si los marcadores no están activos (ver `set_plane_markers`).
        Cada entrada: `{"name": "XY"|"XZ"|"YZ", "corners": [(px, py) x 4],
        "label": (px, py)}`.
        """
        if not self._plane_markers:
            return []
        origen_px = self.project((0.0, 0.0, 0.0))
        marcadores = []
        for name in ("XY", "XZ", "YZ"):
            esquinas = [self.project(punto) for punto in self._plane_quad_3d(name)]
            centro = (
                sum(p[0] for p in esquinas) / 4.0,
                sum(p[1] for p in esquinas) / 4.0,
            )
            # La etiqueta va en el sector exterior del cuadrante (el vértice más
            # lejano al origen proyectado), donde los tres planos no se solapan.
            lejana = max(
                esquinas,
                key=lambda p: (p[0] - origen_px[0]) ** 2 + (p[1] - origen_px[1]) ** 2,
            )
            etiqueta = (0.35 * centro[0] + 0.65 * lejana[0], 0.35 * centro[1] + 0.65 * lejana[1])
            marcadores.append(
                {"name": name, "corners": esquinas, "label": etiqueta, "center": centro}
            )
        return marcadores

    def pick_plane(self, x, y):
        """Plano de origen cuyo cuadrante contiene `(x, y)`, o None.

        Si la cámara es tan oblicua que dos cuadrantes se solapan en el píxel,
        gana el del centro más cercano a la cámara. Con los marcadores apagados
        devuelve None.
        """
        if not self._plane_markers:
            return None
        origen, direccion = self._ray(float(x), float(y))
        normales = {
            "XY": (0.0, 0.0, 1.0),
            "XZ": (0.0, 1.0, 0.0),
            "YZ": (1.0, 0.0, 0.0),
        }
        candidatos = []
        for name in ("XY", "XZ", "YZ"):
            esquinas = [self.project(punto) for punto in self._plane_quad_3d(name)]
            if not _point_in_polygon((float(x), float(y)), esquinas):
                continue
            normal = normales[name]
            denominador = _dot(direccion, normal)
            if abs(denominador) < 1.0e-12:
                continue
            # El plano de origen pasa por (0, 0, 0): t = -(origen · n) / (dir · n).
            alcance = -_dot(origen, normal) / denominador
            if alcance <= 0.0:
                continue
            candidatos.append((alcance, name))
        if not candidatos:
            return None
        candidatos.sort()
        return candidatos[0][1]

    # ------------------------------------------- cubo de vistas (M13) ---

    @classmethod
    def _cube_face_corners(cls, normal):
        """Las 4 esquinas (cubo unitario) de la cara con esa normal saliente."""
        nx, ny, nz = normal
        eje = (0.0, 0.0, 1.0) if abs(nz) < 0.5 else (1.0, 0.0, 0.0)
        t1 = normalize(_cross(normal, eje))
        t2 = _cross(normal, t1)
        esquinas = []
        for signo1, signo2 in ((1.0, 1.0), (-1.0, 1.0), (-1.0, -1.0), (1.0, -1.0)):
            esquinas.append(
                (
                    nx + signo1 * t1[0] + signo2 * t2[0],
                    ny + signo1 * t1[1] + signo2 * t2[1],
                    nz + signo1 * t1[2] + signo2 * t2[2],
                )
            )
        return esquinas

    def _cube_projection(self):
        """Base de la cámara y centro/escala en píxeles del cubo de vistas."""
        right, up, forward = self._basis()
        tamano = float(self.CUBE_SIZE_PX)
        margen = float(self.CUBE_MARGIN_PX)
        cx = float(self.width) - margen - tamano * 0.5
        cy = margen + tamano * 0.5
        escala = tamano * 0.30
        return right, up, forward, cx, cy, escala

    def view_cube_faces(self):
        """Caras visibles del cubo de vistas con su polígono en píxeles.

        Cada entrada: `{"name", "label", "short", "polygon": [(px, py) x 4],
        "center": (px, py)}`, ordenada de la cara más cercana a la cámara a la
        más lejana.
        """
        right, up, forward, cx, cy, escala = self._cube_projection()
        caras = []
        for name, normal in self.CUBE_FACES:
            if _dot(normal, forward) >= -1.0e-9:
                continue
            poligono = []
            for esquina in self._cube_face_corners(normal):
                poligono.append(
                    (
                        cx + _dot(esquina, right) * escala,
                        cy - _dot(esquina, up) * escala,
                    )
                )
            centro = (
                sum(p[0] for p in poligono) / 4.0,
                sum(p[1] for p in poligono) / 4.0,
            )
            caras.append(
                {
                    "name": name,
                    "polygon": poligono,
                    "center": centro,
                    "depth": _dot(normal, forward),
                }
            )
        caras.sort(key=lambda cara: cara["depth"])
        return [
            {
                "name": c["name"],
                "label": self.CUBE_LABELS.get(c["name"], c["name"].upper()),
                "short": self.CUBE_SHORT_LABELS.get(c["name"], c["name"][:4].upper()),
                "polygon": c["polygon"],
                "center": c["center"],
            }
            for c in caras
        ]

    def axis_triad(self):
        """Tríada de ejes X/Y/Z de colores junto al cubo de vistas (como Fusion).

        Cada entrada: `{"axis", "color", "from": (px, py), "to": (px, py),
        "label": (px, py)}`. La dirección en pantalla sale de la base de la cámara.
        """
        right, up, _forward = self._basis()
        tamano = float(self.CUBE_SIZE_PX)
        margen = float(self.CUBE_MARGIN_PX)
        origen = (
            float(self.width) - margen - tamano * 1.25,
            margen + tamano * 0.98,
        )
        largo = tamano * 0.30
        ejes = []
        for nombre, vector, color in self.AXIS_TRIAD:
            dx = _dot(vector, right) * largo
            dy = -_dot(vector, up) * largo
            extremo = (origen[0] + dx, origen[1] + dy)
            ejes.append(
                {
                    "axis": nombre,
                    "color": color,
                    "from": origen,
                    "to": extremo,
                    "label": (extremo[0] + (6.0 if dx >= 0 else -6.0), extremo[1] + (10.0 if dy >= 0 else -2.0)),
                }
            )
        return ejes

    def view_cube_corners(self):
        """Esquinas visibles del cubo con su hotspot cuadrado en píxeles (S11).

        Cada entrada: `{"name": "isometrica", "view": (dx, dy, dz) unitaria,
        "center": (px, py), "polygon": [(px, py) x 4]}`. Un clic en una esquina
        lleva la cámara a la vista isométrica desde esa esquina (todos los ejes).
        """
        right, up, forward, cx, cy, escala = self._cube_projection()
        lado = float(self.CUBE_CORNER_PX) * 0.5
        esquinas = []
        for sx in (-1.0, 1.0):
            for sy in (-1.0, 1.0):
                for sz in (-1.0, 1.0):
                    normales = ((sx, 0.0, 0.0), (0.0, sy, 0.0), (0.0, 0.0, sz))
                    if not any(_dot(n, forward) < -1.0e-9 for n in normales):
                        continue
                    punto = (sx, sy, sz)
                    px = cx + _dot(punto, right) * escala
                    py = cy - _dot(punto, up) * escala
                    esquinas.append(
                        {
                            "name": "isometrica",
                            "view": normalize(punto),
                            "center": (px, py),
                            "polygon": [
                                (px - lado, py - lado),
                                (px + lado, py - lado),
                                (px + lado, py + lado),
                                (px - lado, py + lado),
                            ],
                        }
                    )
        return esquinas

    def home_rect(self):
        """Rectángulo `(x, y, ancho, alto)` del botón «casa», fuera del cubo."""
        right, up, forward, cx, cy, escala = self._cube_projection()
        lado = float(self.CUBE_HOME_PX)
        mitad = escala * 1.7321  # extensión máxima del cubo proyectado
        x = max(2.0, cx - mitad - lado - 8.0)
        y = max(2.0, cy - mitad)
        return (x, y, lado, lado)

    def pick_view_cube_target(self, x, y):
        """Objetivo del cubo de vistas bajo el píxel: casa, esquina o cara.

        Devuelve `{"kind": "home"|"corner"|"face", "name", "view"}` o None.
        Prioridad: casa → esquina → cara (los hotspots chicos ganan al polígono
        grande de la cara que los contiene).
        """
        px, py = float(x), float(y)
        casa = self.home_rect()
        if casa[0] <= px <= casa[0] + casa[2] and casa[1] <= py <= casa[1] + casa[3]:
            return {"kind": "home", "name": "inicio", "view": normalize((1.0, 1.0, 1.0))}
        for esquina in self.view_cube_corners():
            if _point_in_polygon((px, py), esquina["polygon"]):
                return {
                    "kind": "corner",
                    "name": esquina["name"],
                    "view": tuple(esquina["view"]),
                }
        for cara in self.view_cube_faces():
            if _point_in_polygon((px, py), cara["polygon"]):
                normal = dict(self.CUBE_FACES)[cara["name"]]
                return {"kind": "face", "name": cara["name"], "view": tuple(normal)}
        return None

    def pick_view_cube(self, x, y):
        """Cara del cubo de vistas bajo el píxel (`"superior"`, `"frontal"`...), o None."""
        for cara in self.view_cube_faces():
            if _point_in_polygon((float(x), float(y)), cara["polygon"]):
                return cara["name"]
        return None

    def camera_state(self):
        """Estado actual de la cámara como dict serializable."""
        return {
            "position": tuple(self._position),
            "focal_point": tuple(self._focal_point),
            "up": tuple(self._up),
            "parallel_scale": float(self._parallel_scale),
        }

    def apply_camera(self, state):
        """Aplica un estado de cámara (`camera_state` / blanco de `camera_target_*`)."""
        self._position = tuple(float(c) for c in state["position"])
        self._focal_point = tuple(float(c) for c in state["focal_point"])
        self._up = tuple(float(c) for c in state["up"])
        self._parallel_scale = float(state["parallel_scale"])
        return self.camera_state()

    def _target_from(self, aplicar):
        """Calcula el estado de cámara que deja `aplicar()` sin tocar el actual."""
        previo = self.camera_state()
        try:
            aplicar()
            return self.camera_state()
        finally:
            self.apply_camera(previo)

    def camera_target_view(self, name):
        """Estado de cámara de la vista `name` sin mover la cámara actual."""
        return self._target_from(lambda: self.set_view(name))

    def camera_target_plane(self, plane):
        """Estado de cámara normal al plano de croquis `plane`, sin mover la actual."""
        return self._target_from(lambda: self.set_plane_view(plane))

    def camera_target_direction(self, direction):
        """Estado de cámara mirando desde `direction` (esquina del cubo / iso)."""
        return self._target_from(lambda: self.set_view_direction(direction))

    def set_view_direction(self, direction):
        """Orienta la cámara a lo largo de `direction` (vista isométrica de esquina)."""
        vector = tuple(float(c) for c in direction)
        if _dot(vector, vector) < 1.0e-12:
            raise ValueError("dirección de vista nula")
        unitaria = normalize(vector)
        distancia = _sub(self._position, self._focal_point)
        largo = _dot(distancia, distancia) ** 0.5
        if not (largo > 0.0):
            largo = self._parallel_scale * 3.0
        self._position = _add(self._focal_point, _scale(unitaria, largo))
        self._up = (0.0, 1.0, 0.0) if abs(unitaria[2]) > 0.95 else (0.0, 0.0, 1.0)
        self._fit_parallel_scale()
        return unitaria

    def blend_camera(self, a, b, t):
        """Interpola dos estados de cámara: `t=0` → `a`, `t=1` → `b`.

        El foco se interpola lineal, la dirección cámara→foco se interpola sobre la
        esfera (normalizando), la distancia y la escala en forma geométrica, y el
        `up` se interpola y se ortogonaliza contra la dirección resultante.
        """
        avance = max(0.0, min(1.0, float(t)))
        foco_a = tuple(float(c) for c in a["focal_point"])
        foco_b = tuple(float(c) for c in b["focal_point"])
        foco = tuple(foco_a[i] + (foco_b[i] - foco_a[i]) * avance for i in range(3))

        def _dir_largo(estado):
            vector = _sub(estado["position"], estado["focal_point"])
            largo = _dot(vector, vector) ** 0.5
            if largo <= 0.0:
                return (0.0, 0.0, 1.0), 1.0
            return normalize(vector), largo

        dir_a, largo_a = _dir_largo(a)
        dir_b, largo_b = _dir_largo(b)
        mezcla = tuple(dir_a[i] + (dir_b[i] - dir_a[i]) * avance for i in range(3))
        if _dot(mezcla, mezcla) ** 0.5 < 1.0e-9:
            # Direcciones opuestas: no hay suma que normalizar; se gira π rad
            # alrededor de un eje perpendicular a `dir_a` (slerp).
            base = (0.0, 0.0, 1.0) if abs(dir_a[2]) < 0.9 else (1.0, 0.0, 0.0)
            eje = _cross(dir_a, base)
            if _dot(eje, eje) < 1.0e-12:
                eje = _cross(dir_a, (1.0, 0.0, 0.0))
            eje = normalize(eje)
            direccion = normalize(_rotate_about(dir_a, eje, math.pi * avance))
        else:
            direccion = normalize(mezcla)
        largo = math.exp(
            math.log(max(largo_a, 1.0e-9)) * (1.0 - avance) + math.log(max(largo_b, 1.0e-9)) * avance
        )
        scale = math.exp(
            math.log(max(float(a["parallel_scale"]), 1.0e-9)) * (1.0 - avance)
            + math.log(max(float(b["parallel_scale"]), 1.0e-9)) * avance
        )
        up_a = tuple(float(c) for c in a["up"])
        up_b = tuple(float(c) for c in b["up"])
        up_mezcla = tuple(up_a[i] + (up_b[i] - up_a[i]) * avance for i in range(3))
        proyeccion = _dot(up_mezcla, direccion)
        up = tuple(up_mezcla[i] - proyeccion * direccion[i] for i in range(3))
        if _dot(up, up) ** 0.5 < 1.0e-9:
            up = (0.0, 0.0, 1.0) if abs(direccion[2]) < 0.9 else (0.0, 1.0, 0.0)
        up = normalize(up)
        return {
            "position": tuple(foco[i] + direccion[i] * largo for i in range(3)),
            "focal_point": foco,
            "up": up,
            "parallel_scale": scale,
        }

    def set_view(self, name):
        """Reorienta la cámara ortográfica a una cara de cubo (vista de frente).

        `"superior"`, `"inferior"`, `"frontal"`, `"posterior"`, `"derecha"` o
        `"izquierda"`. Devuelve el nombre normalizado; `ValueError` si no existe.
        """
        nombre = str(name).strip().lower()
        if nombre in ("isometrica", "isométrica", "iso", "inicio"):
            self.set_view_direction((1.0, 1.0, 1.0))
            return "isometrica"
        normales = dict(self.CUBE_FACES)
        if nombre not in normales:
            raise ValueError(
                "vista desconocida: %r (use %s)" % (name, ", ".join(sorted(normales)))
            )
        normal = normales[nombre]
        distancia = _sub(self._position, self._focal_point)
        largo = _dot(distancia, distancia) ** 0.5
        if not (largo > 0.0):
            largo = self._parallel_scale * 3.0
        self._position = _add(self._focal_point, _scale(normal, largo))
        self._up = (0.0, 1.0, 0.0) if abs(normal[2]) > 0.5 else (0.0, 0.0, 1.0)
        self._fit_parallel_scale()
        return nombre

    #: Sensibilidad de órbita (radianes por píxel) y límites de cámara.
    ORBIT_SENSITIVITY = 0.006
    ORBIT_MIN_PITCH_DEG = 2.0
    ZOOM_MIN = 1.0e-3
    ZOOM_MAX = 1.0e6

    def orbit_by(self, dx_pixels, dy_pixels, sensitivity=None):
        """Orbita la cámara alrededor del foco (M16).

        `dx_pixels` gira alrededor del eje vertical del mundo (yaw) y `dy_pixels`
        alrededor del eje derecho de la cámara (pitch). La distancia al foco se
        conserva y el pitch se limita a ±(90° − `ORBIT_MIN_PITCH_DEG`) para no
        invertir la vista.
        """
        k = float(self.ORBIT_SENSITIVITY if sensitivity is None else sensitivity)
        vector = _sub(self._position, self._focal_point)
        distancia = _dot(vector, vector) ** 0.5
        if distancia <= 0.0:
            return self.camera_state()
        direccion = normalize(vector)
        arriba = tuple(float(c) for c in self._up)
        if sum(c * c for c in arriba) < 1.0e-12:
            arriba = (0.0, 0.0, 1.0)
        arriba = normalize(arriba)
        eje_vertical = (0.0, 0.0, 1.0)
        if abs(_dot(direccion, eje_vertical)) > 0.999:
            eje_vertical = arriba
        giro = -float(dx_pixels) * k
        direccion = _rotate_about(direccion, eje_vertical, giro)
        arriba = _rotate_about(arriba, eje_vertical, giro)
        eje_derecho = _cross(direccion, eje_vertical)
        if sum(c * c for c in eje_derecho) > 1.0e-12:
            eje_derecho = normalize(eje_derecho)
            inclinacion = -float(dy_pixels) * k
            direccion = _rotate_about(direccion, eje_derecho, inclinacion)
            arriba = _rotate_about(arriba, eje_derecho, inclinacion)
        limite = math.cos(math.radians(self.ORBIT_MIN_PITCH_DEG))
        if abs(direccion[2]) > limite:
            signo = 1.0 if direccion[2] > 0.0 else -1.0
            resto = max(0.0, 1.0 - limite * limite) ** 0.5
            horizontal = (direccion[0], direccion[1])
            largo_h = sum(c * c for c in horizontal) ** 0.5
            if largo_h < 1.0e-12:
                horizontal, largo_h = (1.0, 0.0), 1.0
            direccion = (
                horizontal[0] / largo_h * resto,
                horizontal[1] / largo_h * resto,
                signo * limite,
            )
        direccion = normalize(direccion)
        proyeccion = _dot(arriba, direccion)
        arriba = normalize(
            tuple(arriba[i] - proyeccion * direccion[i] for i in range(3))
        ) if sum(
            (arriba[i] - proyeccion * direccion[i]) ** 2 for i in range(3)
        ) > 1.0e-12 else ((0.0, 1.0, 0.0) if abs(direccion[2]) > 0.9 else (0.0, 0.0, 1.0))
        self._up = arriba
        self._position = _add(self._focal_point, _scale(direccion, distancia))
        return self.camera_state()

    def zoom_by(self, factor):
        """Escala la vista ortográfica (`factor` < 1 acerca, > 1 aleja)."""
        escala = float(self._parallel_scale) * float(factor)
        self._parallel_scale = max(self.ZOOM_MIN, min(self.ZOOM_MAX, escala))
        return self._parallel_scale

    def pan_by(self, dx_pixels, dy_pixels):
        """Desplaza foco y cámara en el plano de la pantalla (arrastre)."""
        right, up, _forward = self._basis()
        por_pixel = 2.0 * float(self._parallel_scale) / max(1.0, float(self.height))
        delta = tuple(
            right[i] * (-float(dx_pixels)) * por_pixel + up[i] * float(dy_pixels) * por_pixel
            for i in range(3)
        )
        self._focal_point = _add(self._focal_point, delta)
        self._position = _add(self._position, delta)
        return self.camera_state()

    def set_plane_view(self, plane):
        """Orienta la cámara normal al plano de croquis `plane` (M13c).

        `plane` es un dict con `origin`, `normal` y `x_axis` (como
        `hk3d.ui.app.PLANOS`). La cámara queda mirando la cara del plano, con el
        eje X del croquis en horizontal: es la vista con la que se croquiza en 3D.
        Devuelve el `up` resultante.
        """
        datos = dict(plane or {})
        origen = tuple(float(c) for c in (datos.get("origin") or (0.0, 0.0, 0.0)))
        normal = normalize(tuple(float(c) for c in (datos.get("normal") or (0.0, 0.0, 1.0))))
        eje_x = normalize(tuple(float(c) for c in (datos.get("x_axis") or (1.0, 0.0, 0.0))))
        arribe = normalize(_cross(normal, eje_x))
        if _dot(arribe, arribe) < 1.0e-12:
            arribe = (0.0, 0.0, 1.0)
        distancia = _sub(self._position, self._focal_point)
        largo = _dot(distancia, distancia) ** 0.5
        if not (largo > 1.0):
            largo = 300.0
        self._focal_point = origen
        self._position = _add(origen, _scale(normal, largo))
        self._up = arribe
        self._fit_parallel_scale()
        return arribe

    def _basis(self):
        """Base de la cámara `(right, true_up, forward)` normalizada."""
        forward = normalize(_sub(self._focal_point, self._position))
        right = normalize(_cross(forward, self._up))
        true_up = _cross(right, forward)
        return right, true_up, forward

    def _fit_parallel_scale(self, margin=1.1):
        """Ajusta `parallel_scale` para que toda la geometría entre en el viewport."""
        right, true_up, _forward = self._basis()
        aspect = float(self.width) / float(self.height)
        corners = []
        if self._bodies:
            for body in self._bodies:
                box = body["bbox"]
                for x in (box[0], box[3]):
                    for y in (box[1], box[4]):
                        for z in (box[2], box[5]):
                            corners.append((x, y, z))
        else:
            # Documento vacío: caja por defecto de ±50 mm. Con un solo punto en
            # el origen la escala quedaba en ~1.1e-6 y los cuadrantes de plano
            # se proyectaban a ±2e9 px (tapaban la pantalla y el pick devolvía
            # plano en cualquier píxel) — hallazgo R3-001 del review.
            corners = [
                (x, y, z)
                for x in (-50.0, 50.0)
                for y in (-50.0, 50.0)
                for z in (-50.0, 50.0)
            ]
        half_width = 0.0
        half_height = 0.0
        for corner in corners:
            delta = _sub(corner, self._position)
            half_width = max(half_width, abs(_dot(delta, right)))
            half_height = max(half_height, abs(_dot(delta, true_up)))
        scale = max(half_height, half_width / aspect, 1e-6) * float(margin)
        self._parallel_scale = scale

    def project(self, point):
        """Proyecta un punto (mm) a píxeles: origen arriba-izquierda, y hacia abajo."""
        right, true_up, _forward = self._basis()
        delta = _sub(point, self._position)
        aspect = float(self.width) / float(self.height)
        xn = _dot(delta, right) / (self._parallel_scale * aspect)
        yn = _dot(delta, true_up) / self._parallel_scale
        return (
            (xn + 1.0) * 0.5 * float(self.width),
            (1.0 - yn) * 0.5 * float(self.height),
        )

    def _project_array(self, points):
        """Proyección vectorizada de un array (N, 3) a píxeles (N, 2)."""
        right, true_up, _forward = self._basis()
        deltas = np.asarray(points, dtype=float) - np.asarray(self._position, dtype=float)
        aspect = float(self.width) / float(self.height)
        xn = deltas.dot(np.asarray(right, dtype=float)) / (
            self._parallel_scale * aspect
        )
        yn = deltas.dot(np.asarray(true_up, dtype=float)) / self._parallel_scale
        pixels = np.empty((deltas.shape[0], 2), dtype=float)
        pixels[:, 0] = (xn + 1.0) * 0.5 * float(self.width)
        pixels[:, 1] = (1.0 - yn) * 0.5 * float(self.height)
        return pixels

    def _ray(self, x, y):
        """Rayo (origen, dirección) de un píxel en proyección ortográfica."""
        right, true_up, forward = self._basis()
        aspect = float(self.width) / float(self.height)
        xn = 2.0 * float(x) / float(self.width) - 1.0
        yn = 1.0 - 2.0 * float(y) / float(self.height)
        origin = _add(
            _add(self._position, _scale(right, xn * self._parallel_scale * aspect)),
            _scale(true_up, yn * self._parallel_scale),
        )
        return origin, forward

    # ----------------------------------------------------------- geometría ---

    def refs(self, kind="face"):
        """Todas las `Ref` del documento del tipo `kind`, en orden canónico."""
        if kind not in self._refs:
            raise ValueError("kind inválido %r (use 'face', 'edge' o 'vertex')" % (kind,))
        return list(self._refs[kind])

    def triangle_map(self):
        """Copia del mapa `{triángulo canónico: (feature_id, topo_id)}`."""
        return dict(self._triangle_map)

    def resolve_shape(self, ref):
        """Sub-forma física de `ref` vía `TopoId.resolve` del documento."""
        topo = document_topo(self.doc)
        feature_id = getattr(ref, "feature_id", None)
        if (
            feature_id in self._shapes
            and feature_id != self._current_feature
        ):
            # `TopoId.resolve` busca en el último shape registrado: si la ref es
            # de otra feature (documento multi-cuerpo o feature intermedia), se
            # registra su forma fuente como hace `features.base.resolve_ref`.
            feature = self.doc.features.get(feature_id)
            topo.register(
                self._shapes[feature_id],
                feature_id,
                operation=str(getattr(feature, "type", "body")),
            )
            self._current_feature = feature_id
        return topo.resolve(feature_id, getattr(ref, "topo_id", None))

    # ------------------------------------------------------------ picking ---

    def pick(self, x, y, kind="face"):
        """Pickea en el píxel `(x, y)` y devuelve `Ref` o `None` si es el fondo.

        `kind`: `"face"` (rayo contra la malla teselada → `triangle_map()`),
        `"edge"` o `"vertex"` (sub-formas proyectadas dentro de
        `pick_tolerance` píxeles).
        """
        if kind not in ("face", "edge", "vertex"):
            raise ValueError("kind inválido %r (use 'face', 'edge' o 'vertex')" % (kind,))
        if kind == "face":
            return self._pick_face(x, y)
        if kind == "edge":
            return self._pick_edge(x, y)
        return self._pick_vertex(x, y)

    def _body_offset(self, feature_id):
        return self._offsets.get(feature_id, (0.0, 0.0, 0.0))

    def _pick_face(self, x, y):
        if self._tri_points.shape[0] == 0:
            return None
        origin, direction = self._ray(x, y)
        direction = np.asarray(direction, dtype=float)
        origin = np.asarray(origin, dtype=float)
        offsets = np.asarray(
            [self._body_offset(fid) for fid in self._tri_body_fids], dtype=float
        )
        points = self._tri_points + offsets[:, None, :]
        v0 = points[:, 0, :]
        edge1 = points[:, 1, :] - v0
        edge2 = points[:, 2, :] - v0
        pvec = np.cross(direction, edge2)
        det = np.einsum("ij,ij->i", edge1, pvec)
        valid = np.abs(det) > 1e-12
        safe_det = np.where(valid, det, 1.0)
        inv = 1.0 / safe_det
        tvec = origin - v0
        u = np.einsum("ij,ij->i", tvec, pvec) * inv
        qvec = np.cross(tvec, edge1)
        v = qvec.dot(direction) * inv
        t = np.einsum("ij,ij->i", edge2, qvec) * inv
        hits = valid & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1.0 + 1e-9) & (t > 1e-9)
        if not bool(hits.any()):
            return None
        candidates = np.flatnonzero(hits)
        nearest = int(candidates[int(np.argmin(t[candidates]))])
        key = self._tri_keys[nearest]
        feature_id, topo_id = self._triangle_map[key]
        return Ref(feature_id=feature_id, topo_id=topo_id, kind="face")

    def _depth(self, display_point):
        """Profundidad (mm) de un punto ya desplazado según la cámara."""
        _right, _up, forward = self._basis()
        return _dot(_sub(display_point, self._position), forward)

    def _pick_edge(self, x, y):
        if not self._edges:
            return None
        tolerance = float(self.pick_tolerance)
        best = None
        for samples, ref, feature_id in self._edges:
            display = samples + np.asarray(
                self._body_offset(feature_id), dtype=float
            )
            pixels = self._project_array(display)
            for index in range(pixels.shape[0] - 1):
                ax, ay = pixels[index]
                bx, by = pixels[index + 1]
                distance = _point_segment_distance(x, y, ax, ay, bx, by)
                if distance > tolerance:
                    continue
                midpoint = (display[index] + display[index + 1]) * 0.5
                depth = self._depth(tuple(midpoint))
                candidate = (distance, depth, ref)
                if best is None or (candidate[0], candidate[1]) < (best[0], best[1]):
                    best = candidate
        return best[2] if best is not None else None

    def _pick_vertex(self, x, y):
        if not self._vertices:
            return None
        tolerance = float(self.pick_tolerance)
        best = None
        for point, ref, feature_id in self._vertices:
            display = _add(point, self._body_offset(feature_id))
            px, py = self.project(display)
            distance = math.hypot(px - float(x), py - float(y))
            if distance > tolerance:
                continue
            depth = self._depth(display)
            candidate = (distance, depth, ref)
            if best is None or (candidate[0], candidate[1]) < (best[0], best[1]):
                best = candidate
        return best[2] if best is not None else None

    # ------------------------------------------------------------ medir ----

    def measure_distance(self, ref_a, ref_b):
        """Distancia mínima exacta entre dos sub-formas referenciadas (mm)."""
        shape_a = self.resolve_shape(ref_a)
        shape_b = self.resolve_shape(ref_b)
        return distance_between_shapes(shape_a, shape_b)

    def measure_angle(self, ref_a, ref_b):
        """Ángulo entre dos caras planas referenciadas (grados, 0..180)."""
        if getattr(ref_a, "kind", "face") != "face" or getattr(ref_b, "kind", "face") != "face":
            raise ValueError("el ángulo solo se mide entre caras (Ref.kind == 'face')")
        shape_a = self.resolve_shape(ref_a)
        shape_b = self.resolve_shape(ref_b)
        return measure_angle_shapes(shape_a, shape_b)

    # ---------------------------------------------------------- sección ----

    @property
    def section_result(self):
        """Última `SectionResult` calculada (estado de vista), o `None`."""
        return self._section

    def section(self, origin, normal):
        """Sección plana del documento: `SectionResult` (estado de vista).

        No modifica el documento. Lanza `ValueError` si la normal es nula.
        """
        origin = tuple(float(value) for value in origin)
        if len(origin) != 3:
            raise ValueError("origin debe tener 3 componentes")
        normal_values = tuple(float(value) for value in normal)
        if len(normal_values) != 3:
            raise ValueError("normal debe tener 3 componentes")
        unit_normal = normalize(normal_values)  # ValueError si es nula
        loops = []
        areas = []
        closed_flags = []
        total = 0.0
        for body in self._bodies:
            body_loops, body_areas, body_closed = _section_shape(
                body["shape"], origin, unit_normal
            )
            if not body_loops:
                continue
            loops.extend(body_loops)
            areas.extend(body_areas)
            closed_flags.append(body_closed)
            total += _net_area(body_loops, body_areas, origin, unit_normal)
        result = SectionResult(
            origin=origin,
            normal=unit_normal,
            loops=loops,
            areas=areas,
            area=total,
            closed=bool(loops) and all(closed_flags),
        )
        self._section = result
        return result

    def clear_section(self):
        """Quita la sección del estado de vista."""
        self._section = None

    # -------------------------------------------------------- explosión ----

    @property
    def explode_factor(self):
        """Factor de explosión vigente (0.0 = sin desplazamiento)."""
        return self._explode_factor

    def _compute_offsets(self):
        """Desplazamientos (mm) por cuerpo para el factor de explosión vigente."""
        bodies = self._bodies
        if not bodies or self._explode_factor <= 0.0:
            return {body["feature_id"]: (0.0, 0.0, 0.0) for body in bodies}
        if len(bodies) == 1:
            # Un único cuerpo: la explosión lo deja sin desplazamiento (S6).
            return {bodies[0]["feature_id"]: (0.0, 0.0, 0.0)}
        centroids = [body["centroid"] for body in bodies]
        center = (
            sum(c[0] for c in centroids) / len(centroids),
            sum(c[1] for c in centroids) / len(centroids),
            sum(c[2] for c in centroids) / len(centroids),
        )
        boxes = [body["bbox"] for body in bodies]
        span = max(
            max(box[3] for box in boxes) - min(box[0] for box in boxes),
            max(box[4] for box in boxes) - min(box[1] for box in boxes),
            max(box[5] for box in boxes) - min(box[2] for box in boxes),
            1.0,
        )
        spacing = 0.5 * span * self._explode_factor
        offsets = {}
        for body in bodies:
            delta = _sub(body["centroid"], center)
            length = math.sqrt(_dot(delta, delta))
            direction = (
                _scale(delta, 1.0 / length) if length > 1e-9 else (1.0, 0.0, 0.0)
            )
            offsets[body["feature_id"]] = _scale(direction, spacing)
        return offsets

    def explode_offsets(self):
        """Copia de `{feature_id: (dx, dy, dz)}` con los desplazamientos de vista."""
        return dict(self._offsets)

    def set_explode(self, factor):
        """Fija el factor de explosión (estado de vista) y devuelve los offsets.

        Solo cambia el estado de vista: el documento (`doc.to_dict()`) y la
        geometría del kernel no se tocan. Con un único cuerpo los offsets son
        nulos. Lanza `ValueError` si el factor es negativo.
        """
        value = float(factor)
        if value < 0.0 or value != value:  # NaN también es inválido
            raise ValueError("el factor de explosión debe ser >= 0 (recibido %r)" % (factor,))
        self._explode_factor = value
        self._offsets = self._compute_offsets()
        return dict(self._offsets)

    # ------------------------------------------------------------ render ---

    def body_meshes(self):
        """`[(feature_id, pyvista.PolyData)]` de los cuerpos, con la explosión aplicada.

        Cada malla lleva `cell_data["triangle"]` con el índice de la celda dentro
        de los triángulos del cuerpo (para resaltar una `Ref`); la identidad
        estable es `triangle_map()`, no ese índice.
        """
        import pyvista as pv

        meshes = []
        for body in self._bodies:
            offset = np.asarray(
                self._body_offset(body["feature_id"]), dtype=float
            )
            vertices = body["vertices"] + offset
            triangles = body["triangles"]
            count = triangles.shape[0]
            if count:
                faces = np.hstack(
                    [np.full((count, 1), 3, dtype=np.int64), triangles]
                ).ravel()
            else:
                faces = np.zeros(0, dtype=np.int64)
            mesh = pv.PolyData(vertices, faces)
            mesh.cell_data["triangle"] = np.arange(count, dtype=np.int64)
            meshes.append((body["feature_id"], mesh))
        return meshes

    def edges_polydata(self):
        """Aristas de todos los cuerpos (con la explosión aplicada) o `None`."""
        import pyvista as pv

        if not self._edges:
            return None
        points = []
        lines = []
        offset = 0
        for samples, _ref, feature_id in self._edges:
            display = samples + np.asarray(
                self._body_offset(feature_id), dtype=float
            )
            points.extend(display.tolist())
            lines.append(display.shape[0])
            lines.extend(range(offset, offset + display.shape[0]))
            offset += display.shape[0]
        mesh = pv.PolyData(np.asarray(points, dtype=float))
        mesh.lines = np.asarray(lines, dtype=np.int64)
        return mesh

    def render_to_image(self, width=None, height=None):
        """Renderiza la escena con un `Plotter(off_screen=True)` → array (H, W, 3)."""
        import pyvista as pv

        width = int(width if width is not None else self.width)
        height = int(height if height is not None else self.height)
        pv.OFF_SCREEN = True
        plotter = pv.Plotter(off_screen=True, window_size=(width, height))
        try:
            plotter.set_background("white")
            for _feature_id, mesh in self.body_meshes():
                if mesh.n_cells:
                    plotter.add_mesh(
                        mesh,
                        color="#c8c8c8",
                        show_edges=True,
                        edge_color="#606060",
                        lighting=True,
                    )
            edges = self.edges_polydata()
            if edges is not None:
                plotter.add_mesh(edges, color="#202020", line_width=1)
            plotter.camera_position = [
                self._position,
                self._focal_point,
                self._up,
            ]
            plotter.camera.parallel_projection = True
            plotter.camera.parallel_scale = self._parallel_scale
            image = plotter.screenshot(return_img=True)
        finally:
            plotter.close()
        return image


def _net_area(loops, magnitudes, origin, normal):
    """Área neta de una lista de contornos (exteriores menos huecos)."""
    _n, axis_u, axis_v = _point_plane_basis(normal)
    polygons = []
    for polyline in loops:
        polygons.append(
            [
                (_dot(_sub(point, origin), axis_u), _dot(_sub(point, origin), axis_v))
                for point in polyline
            ]
        )
    total = 0.0
    for index, magnitude in enumerate(magnitudes):
        depth = 0
        probe = polygons[index][0]
        for other, polygon in enumerate(polygons):
            if other == index:
                continue
            if len(polygon) >= 3 and _point_in_polygon(probe, polygon):
                depth += 1
        total += magnitude if depth % 2 == 0 else -magnitude
    return total


def _point_segment_distance(x, y, ax, ay, bx, by):
    """Distancia (píxeles) del punto (x, y) al segmento (a, b)."""
    px = float(x) - ax
    py = float(y) - ay
    dx = bx - ax
    dy = by - ay
    length_sq = dx * dx + dy * dy
    if length_sq <= 0.0:
        return math.hypot(px, py)
    t = max(0.0, min(1.0, (px * dx + py * dy) / length_sq))
    return math.hypot(px - t * dx, py - t * dy)


# --------------------------------------------------------------- Qt --------


def _array_to_qimage(image):
    """Convierte un array RGB (H, W, 3) de VTK en un `QImage` copiado."""
    from PySide6 import QtGui

    array = np.ascontiguousarray(image)
    height, width = int(array.shape[0]), int(array.shape[1])
    qimage = QtGui.QImage(
        array.data, width, height, 3 * width, QtGui.QImage.Format_RGB888
    )
    return qimage.copy()


def _build_widget_class():
    """Define `ViewportWidget` (se importa PySide6 aquí para no cargarlo siempre)."""
    from PySide6 import QtCore, QtGui, QtWidgets

    class ViewportWidget(QtWidgets.QWidget):
        """Widget Qt del viewport 3D, embebible en un QMainWindow.

        Uso desde `hk3d/ui/app.py`:

            self.viewport_widget = ViewportWidget(doc, kernel, parent=self)
            layout.addWidget(self.viewport_widget)
            self.viewport_widget.refPicked.connect(self._on_ref_picked)
            # cambiar a picking de aristas/vértices:
            self.viewport_widget.pick_kind = "edge"

        Mantiene `self.viewport` (la instancia de `Viewport` con toda la API de
        cámara/picking/medir/sección/explosión). El render es off-screen
        (`Plotter(off_screen=True)` + `QPainter`), por lo que no abre ninguna
        ventana de VTK y funciona con `QT_QPA_PLATFORM=offscreen`.
        """

        #: Emitida con la `Ref` pickeada cuando el clic da sobre geometría.
        refPicked = QtCore.Signal(object)
        #: Emitida con el nombre del plano de origen elegido (M13, S3).
        planePicked = QtCore.Signal(str)
        #: Emitida con la vista elegida en el cubo de vistas (M13, S4).
        viewChanged = QtCore.Signal(str)
        #: Emitida al hacer doble clic en un plano: solo alinea la vista (M16).
        planeAligned = QtCore.Signal(str)

        def __init__(
            self,
            document=None,
            kernel=None,
            width=DEFAULT_WIDTH,
            height=DEFAULT_HEIGHT,
            parent=None,
        ):
            super().__init__(parent)
            if document is None:
                from ..core.model import Document

                document = Document(name="documento vacío")
            if kernel is None:
                kernel = OccBackend()
            self.viewport = Viewport(document, kernel, width=width, height=height)
            self.pick_kind = "face"
            self._image = None
            self._dirty = True
            self._animation = None
            self._timer = None
            self._hover_target = None
            self._drag = None
            self._drag_threshold_px = 3.0
            #: Espera del clic simple en plano antes de crear el croquis. `None`
            #: = intervalo de doble clic de la plataforma + 50 ms (el doble clic
            #: nunca llega tarde aunque el sistema use 500 ms).
            self.plane_click_delay_ms = None
            self._pending_plane = None
            self._plane_timer = None
            self.setMinimumSize(160, 120)
            self.resize(int(width), int(height))

        # -------------------------------------------------------- API ----

        def set_document(self, document, kernel=None):
            """Cambia el documento mostrado y marca la imagen como obsoleta."""
            self.viewport.set_document(document, kernel)
            self._invalidate()

        def refresh(self):
            """Recomputa el documento y vuelve a renderizar en el próximo repaint."""
            self.viewport.refresh()
            self._invalidate()

        def pick_at(self, x, y, kind=None):
            """Pickea en `(x, y)` (píxeles del widget) y emite `refPicked`."""
            ref = self.viewport.pick(x, y, kind=kind or self.pick_kind)
            if ref is not None:
                self.refPicked.emit(ref)
            return ref

        def render_image(self):
            """Imagen Qt (`QImage`) de la escena; se re-renderiza solo si cambió."""
            if self._image is None or self._dirty:
                image = self.viewport.render_to_image(
                    max(1, self.viewport.width), max(1, self.viewport.height)
                )
                self._image = _array_to_qimage(image)
                self._dirty = False
            return self._image

        # ------------------------------------ alineación animada (M14) --

        def is_animating(self):
            """True mientras hay una transición de cámara en curso."""
            return self._animation is not None

        def animate_from(self, state_from, state_to, duration_ms=220):
            """Anima la cámara de `state_from` a `state_to` (dicts de `camera_state`)."""
            if self._timer is None:
                self._timer = QtCore.QTimer(self)
                self._timer.setInterval(16)
                self._timer.timeout.connect(self._animation_tick)
            self._animation = {
                "from": dict(state_from),
                "to": dict(state_to),
                "inicio": time.monotonic(),
                "duracion": max(1, int(duration_ms)) / 1000.0,
            }
            self._timer.start()
            return True

        def animate_to(self, state_to, duration_ms=220):
            """Anima la cámara desde su estado actual hasta `state_to`."""
            return self.animate_from(self.viewport.camera_state(), state_to, duration_ms)

        def animate_to_view(self, name, duration_ms=220):
            """Anima la cámara hasta la vista `name` del cubo (superior, frontal...)."""
            return self.animate_to(self.viewport.camera_target_view(name), duration_ms)

        def animate_to_plane(self, plane, duration_ms=220):
            """Anima la cámara hasta quedar normal al plano de croquis `plane`."""
            return self.animate_to(self.viewport.camera_target_plane(plane), duration_ms)

        @staticmethod
        def _ease(t):
            """Suavizado (smoothstep) para el avance de la animación."""
            return t * t * (3.0 - 2.0 * t)

        def _animation_tick(self):
            animacion = self._animation
            if animacion is None:
                if self._timer is not None:
                    self._timer.stop()
                return None
            avance = (time.monotonic() - animacion["inicio"]) / animacion["duracion"]
            if avance >= 1.0:
                return self.finish_animation()
            suave = self._ease(max(0.0, avance))
            estado = self.viewport.blend_camera(animacion["from"], animacion["to"], suave)
            self.viewport.apply_camera(estado)
            self._invalidate()
            return estado

        def cancel_animation(self):
            """Cancela la animación en curso sin mover la cámara actual."""
            self._animation = None
            if self._timer is not None:
                self._timer.stop()
            return None

        def finish_animation(self):
            """Termina ya la animación en curso y deja la cámara en el blanco."""
            animacion = self._animation
            self._animation = None
            if self._timer is not None:
                self._timer.stop()
            if animacion is not None:
                self.viewport.apply_camera(animacion["to"])
                self._invalidate()
            return None

        # -------------------------------------- mouse: órbita/zoom (M16) --

        def drag_start(self, x, y, pan=False):
            """Empieza un arrastre: órbita, o paneo si `pan` (Shift)."""
            self._drag = {
                "x": float(x),
                "y": float(y),
                "x0": float(x),
                "y0": float(y),
                "pan": bool(pan),
                "activo": False,
            }
            return self._drag

        def drag_move(self, x, y):
            """Mueve el arrastre: orbita (o panea) si pasó el umbral."""
            arrastre = self._drag
            if arrastre is None:
                return None
            dx = float(x) - arrastre["x"]
            dy = float(y) - arrastre["y"]
            if not arrastre["activo"]:
                if math.hypot(float(x) - arrastre["x0"], float(y) - arrastre["y0"]) < self._drag_threshold_px:
                    return None
                arrastre["activo"] = True
                self.cancel_animation()
            arrastre["x"] = float(x)
            arrastre["y"] = float(y)
            if arrastre["pan"]:
                self.viewport.pan_by(dx, dy)
            else:
                self.viewport.orbit_by(dx, dy)
            self._invalidate()
            return arrastre

        def drag_end(self):
            """Termina el arrastre; devuelve True si hubo órbita/paneo real."""
            arrastre = self._drag
            self._drag = None
            return bool(arrastre and arrastre["activo"])

        def wheel_at(self, x, y, delta):
            """Rueda del mouse: acerca (`delta` > 0) o aleja la vista."""
            self.cancel_animation()
            factor = 1.12 ** (-float(delta) / 120.0)
            escala = self.viewport.zoom_by(factor)
            self._invalidate()
            return escala

        def has_pending_plane_click(self):
            """True si hay un clic en plano esperando confirmación (ver doble clic)."""
            return self._pending_plane is not None

        def flush_plane_click(self):
            """Confirma el clic pendiente en un plano (emite `planePicked`)."""
            pendiente = self._pending_plane
            self._pending_plane = None
            if self._plane_timer is not None:
                self._plane_timer.stop()
            if pendiente is None:
                return None
            self.planePicked.emit(pendiente)
            return pendiente

        def double_click_at(self, x, y):
            """Doble clic: si cae en un plano, alinea la vista y NO crea croquis."""
            if not self.viewport.plane_markers_visible():
                return None
            plano = self.viewport.pick_plane(float(x), float(y))
            if plano is None:
                return None
            self._pending_plane = None
            if self._plane_timer is not None:
                self._plane_timer.stop()
            self.animate_to_plane(PLANOS_DEFAULT.get(plano, {}))
            self.planeAligned.emit(plano)
            return "alinear:%s" % plano

        def click_at(self, x, y):
            """Resuelve un clic: cubo de vistas → plano de croquis → geometría.

            Devuelve `"vista:<nombre>"`, `"plano:<nombre>"`, la `Ref` pickeada o None.
            """
            objetivo = self.viewport.pick_view_cube_target(x, y)
            if objetivo is not None:
                self.animate_to(
                    self.viewport.camera_target_direction(objetivo["view"])
                )
                self.viewChanged.emit(objetivo["name"])
                return "vista:%s" % objetivo["name"]
            if self.viewport.plane_markers_visible():
                plano = self.viewport.pick_plane(x, y)
                if plano is not None:
                    espera = self.plane_click_delay_ms
                    if espera is None:
                        espera = (
                            QtWidgets.QApplication.doubleClickInterval() + 50
                        )
                    espera = int(espera)
                    if espera > 0:
                        self._pending_plane = plano
                        if self._plane_timer is None:
                            self._plane_timer = QtCore.QTimer(self)
                            self._plane_timer.setSingleShot(True)
                            self._plane_timer.timeout.connect(self.flush_plane_click)
                        self._plane_timer.start(espera)
                        return "plano:%s" % plano
                    self.planePicked.emit(plano)
                    return "plano:%s" % plano
            return self.pick_at(x, y)

        # --------------------------------------------------- eventos ----

        def _invalidate(self):
            self._image = None
            self._dirty = True
            self.update()

        def resizeEvent(self, event):
            size = event.size()
            self.viewport.set_size(max(1, size.width()), max(1, size.height()))
            self._invalidate()
            super().resizeEvent(event)

        def paint_overlays(self, painter):
            """Dibuja los cuadrantes de plano y el cubo de vistas (M13, S3/S4)."""
            vp = self.viewport
            if vp.plane_markers_visible():
                for marcador in vp.plane_markers():
                    poligono = QtGui.QPolygonF(
                        [QtCore.QPointF(float(x), float(y)) for x, y in marcador["corners"]]
                    )
                    painter.setPen(QtGui.QPen(QtGui.QColor("#e0a800"), 1.6))
                    painter.setBrush(QtGui.QColor(255, 213, 79, 90))
                    painter.drawPolygon(poligono)
                    painter.setPen(QtGui.QPen(QtGui.QColor("#7a5c00"), 1.4))
                    painter.drawText(
                        QtCore.QPointF(float(marcador["label"][0]) - 8.0, float(marcador["label"][1]) + 4.0),
                        marcador["name"],
                    )
            sombreado = {
                "superior": QtGui.QColor(246, 249, 252, 240),
                "inferior": QtGui.QColor(202, 212, 222, 240),
                "frontal": QtGui.QColor(228, 236, 243, 240),
                "posterior": QtGui.QColor(214, 224, 233, 240),
                "derecha": QtGui.QColor(206, 218, 229, 240),
                "izquierda": QtGui.QColor(236, 242, 247, 240),
            }
            for cara in reversed(vp.view_cube_faces()):
                poligono = QtGui.QPolygonF(
                    [QtCore.QPointF(float(x), float(y)) for x, y in cara["polygon"]]
                )
                painter.setPen(QtGui.QPen(QtGui.QColor("#7d8b99"), 1.2))
                painter.setBrush(sombreado.get(cara["name"], QtGui.QColor(236, 239, 243, 220)))
                painter.drawPolygon(poligono)
                fuente = painter.font()
                fuente.setPointSize(6)
                fuente.setBold(True)
                painter.setFont(fuente)
                painter.setPen(QtGui.QPen(QtGui.QColor("#33414f"), 1.0))
                xs = [p[0] for p in cara["polygon"]]
                ancho_cara = max(xs) - min(xs)
                texto = cara["label"]
                ancho = painter.fontMetrics().horizontalAdvance(texto)
                if ancho > ancho_cara * 0.82:
                    texto = cara.get("short", texto)
                    ancho = painter.fontMetrics().horizontalAdvance(texto)
                painter.drawText(
                    QtCore.QPointF(float(cara["center"][0]) - ancho / 2.0, float(cara["center"][1]) + 3.0),
                    texto,
                )
            # Hotspots de esquina (clic → vista isométrica).
            for esquina in vp.view_cube_corners():
                poligono = QtGui.QPolygonF(
                    [QtCore.QPointF(float(x), float(y)) for x, y in esquina["polygon"]]
                )
                destacada = self._hover_target == "esquina:%s" % (esquina["view"],)
                painter.setPen(QtGui.QPen(QtGui.QColor("#4c8bf5"), 1.2))
                painter.setBrush(
                    QtGui.QColor(219, 234, 254, 235) if destacada else QtGui.QColor(226, 238, 255, 210)
                )
                painter.drawPolygon(poligono)
            # Botón «casa» (vuelve a la isométrica por defecto).
            casa = vp.home_rect()
            painter.setPen(QtGui.QPen(QtGui.QColor("#51606f"), 1.1))
            painter.setBrush(QtGui.QColor(255, 255, 255, 225))
            painter.drawRoundedRect(
                QtCore.QRectF(float(casa[0]), float(casa[1]), float(casa[2]), float(casa[3])), 3.0, 3.0
            )
            painter.setPen(QtGui.QPen(QtGui.QColor("#3b4a58"), 1.2))
            techo = QtGui.QPolygonF(
                [
                    QtCore.QPointF(casa[0] + casa[2] * 0.5, casa[1] + casa[3] * 0.22),
                    QtCore.QPointF(casa[0] + casa[2] * 0.86, casa[1] + casa[3] * 0.52),
                    QtCore.QPointF(casa[0] + casa[2] * 0.14, casa[1] + casa[3] * 0.52),
                ]
            )
            painter.drawPolygon(techo)
            painter.drawRect(
                QtCore.QRectF(
                    casa[0] + casa[2] * 0.30,
                    casa[1] + casa[3] * 0.50,
                    casa[2] * 0.40,
                    casa[3] * 0.30,
                )
            )
            painter.setBrush(QtCore.Qt.NoBrush)
            fuente = painter.font()
            fuente.setPointSize(7)
            fuente.setBold(True)
            painter.setFont(fuente)
            for eje in vp.axis_triad():
                painter.setPen(QtGui.QPen(QtGui.QColor(eje["color"]), 1.8))
                painter.drawLine(
                    QtCore.QPointF(float(eje["from"][0]), float(eje["from"][1])),
                    QtCore.QPointF(float(eje["to"][0]), float(eje["to"][1])),
                )
                painter.drawText(
                    QtCore.QPointF(float(eje["label"][0]), float(eje["label"][1])), eje["axis"]
                )

        def paintEvent(self, event):
            painter = QtGui.QPainter(self)
            try:
                painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
                painter.drawImage(0, 0, self.render_image())
                self.paint_overlays(painter)
            finally:
                painter.end()

        def hover_at(self, x, y):
            """Guarda el hotspot del cubo bajo el cursor (para el resaltado)."""
            objetivo = self.viewport.pick_view_cube_target(x, y)
            clave = None
            if objetivo is not None:
                if objetivo["kind"] == "corner":
                    clave = "esquina:%s" % (objetivo["view"],)
                elif objetivo["kind"] == "home":
                    clave = "casa"
                else:
                    clave = "cara:%s" % objetivo["name"]
            if clave != self._hover_target:
                self._hover_target = clave
                self._invalidate()
            return clave

        def mouseMoveEvent(self, event):
            position = event.position() if hasattr(event, "position") else event.pos()
            if self._drag is not None:
                self.drag_move(float(position.x()), float(position.y()))
            elif self._animation is None:
                self.hover_at(float(position.x()), float(position.y()))
            super().mouseMoveEvent(event)

        def mousePressEvent(self, event):
            if event.button() == QtCore.Qt.LeftButton:
                position = event.position() if hasattr(event, "position") else event.pos()
                modificadores = event.modifiers() if hasattr(event, "modifiers") else QtCore.Qt.NoModifier
                self.drag_start(
                    float(position.x()),
                    float(position.y()),
                    pan=bool(modificadores & QtCore.Qt.ShiftModifier),
                )
            super().mousePressEvent(event)

        def mouseReleaseEvent(self, event):
            if event.button() == QtCore.Qt.LeftButton and self._drag is not None:
                arrastre = self._drag
                if not self.drag_end():
                    self.click_at(arrastre["x0"], arrastre["y0"])
            super().mouseReleaseEvent(event)

        def mouseDoubleClickEvent(self, event):
            if event.button() == QtCore.Qt.LeftButton:
                position = event.position() if hasattr(event, "position") else event.pos()
                resultado = self.double_click_at(float(position.x()), float(position.y()))
                if resultado is not None:
                    return
            super().mouseDoubleClickEvent(event)

        def wheelEvent(self, event):
            position = event.position() if hasattr(event, "position") else event.pos()
            delta = event.angleDelta().y() if hasattr(event, "angleDelta") else 0
            self.wheel_at(float(position.x()), float(position.y()), delta)
            event.accept()

    ViewportWidget.__qualname__ = "ViewportWidget"
    return ViewportWidget


ViewportWidget = _build_widget_class()
