# -*- coding: utf-8 -*-
"""Chequeo de imprimibilidad antes de slicear (M6: S2).

`check(shape, min_wall_mm=1.2, max_overhang_deg=45.0, build_dir=(0,0,1))`
analiza el sólido BRep (OCCT, en proceso) y devuelve:

    {
      "overhangs": [{"area_mm2", "angle_deg", "face_ref", "normal"}],
      "min_wall_mm": <espesor mínimo medido en mm, o None>,
      "thin_walls": [{"thickness_mm", "area_mm2", "face_ref", "face_refs"}],
      "bridges": [{"area_mm2", "z_mm", "face_ref"}],
      "wall_threshold_mm", "max_overhang_deg", "build_dir",
    }

Reglas geométricas (exactas, con `n` normal saliente unitaria de la cara y `d`
el eje de construcción normalizado):

- **Overhang**: `n·d < -sin(max_overhang_deg)` y la cara no apoya en la placa.
  `angle_deg` es el ángulo del plano de la cara respecto del plano de apoyo
  medido sobre la normal, `asin(-n·d)`: 0° = cara vertical (paralela al eje de
  construcción) y 90° = cara horizontal mirando hacia abajo (techo). Con el
  umbral 45° quedan marcadas las caras que miran hacia abajo a menos de 45° del
  plano de apoyo, que es el criterio clásico de soporte del slicer.
- **Pared mínima**: pares de caras planas enfrentadas (`n1·n2` < -0.95) que no
  comparten aristas; se mide la distancia mínima exacta entre superficies con
  `BRepExtrema_DistShapeShape`. `min_wall_mm` del resultado es el espesor medido
  y `thin_walls` lista los pares por debajo de `min_wall_mm` (parámetro).
- **Puente**: cara horizontal mirando hacia abajo (`n·d` ≈ -1) que no apoya en
  la placa, es decir con vacío debajo; se reporta su área y su altura `z_mm`.
  Un puente es también un overhang de 90°: aparece en las dos listas.
- **Placa de apoyo**: las caras cuyos vértices están a la mínima cota del
  sólido según `d` (contacto con la cama) nunca se reportan.

Las caras curvas se evalúan por triángulos de la teselación del kernel
(`hk3d/io/stl.py::tessellate_shape`). `face_ref` es `"face-<i>"` (mismo esquema
que `kernel.tessellate`) o el topo_id registrado si se pasa `topo` (`TopoId`).
Unidades: mm y grados.

Depende de: OCP (`BRepExtrema_DistShapeShape`) y `hk3d/kernel/shapes.py`.
"""

import math

from OCP.BRepExtrema import BRepExtrema_DistShapeShape

from ..kernel.shapes import (
    face_area,
    face_centroid,
    face_normal,
    normalize,
    shape_bbox,
    unique_subshapes,
    vertex_point,
)

__all__ = [
    "DEFAULT_MAX_OVERHANG_DEG",
    "DEFAULT_MIN_WALL_MM",
    "check",
    "check_buildability",
]

#: Espesor mínimo de pared aceptado por defecto (mm).
DEFAULT_MIN_WALL_MM = 1.2
#: Ángulo máximo de voladizo aceptado por defecto (grados).
DEFAULT_MAX_OVERHANG_DEG = 45.0

#: Tolerancia mínima de contacto con la placa de apoyo (mm).
_PLATE_TOL = 1e-6
#: `n1·n2` máximo para considerar dos caras planas enfrentadas (≈18° de desvío).
_OPPOSITE_DOT = -0.95
#: `|n·d|` mínimo para considerar una cara horizontal (cos 1°).
_HORIZONTAL_DOT = 0.99985
#: Distancia mínima (mm) para considerar un par de caras como pared.
_MIN_WALL_PAIR_DISTANCE = 1e-6


# ------------------------------------------------------------- vectores ----


def _dot(a, b):
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def _clamp(value, low=-1.0, high=1.0):
    return low if value < low else (high if value > high else value)


def _overhang_angle_deg(nd):
    """Ángulo (0..90°) entre la normal de la cara y el plano de apoyo."""
    return math.degrees(math.asin(_clamp(-nd)))


def _support_axis(build_dir):
    """Eje de construcción unitario."""
    axis = normalize((float(build_dir[0]), float(build_dir[1]), float(build_dir[2])))
    return axis


# ---------------------------------------------------------------- caras ----


def _face_refs(shape, faces, topo=None):
    """Referencia de cada cara: topo_id registrado o `"face-<i>"` canónico."""
    if topo is not None:
        try:
            candidate = list(topo.ids_of(shape, "face"))
        except Exception:
            candidate = []
        if len(candidate) == len(faces):
            return candidate
    return ["face-%d" % index for index in range(len(faces))]


def _lowest_level(face, axis):
    """Cota mínima de la cara según el eje de construcción (mm)."""
    points = [vertex_point(v) for v in unique_subshapes(face, "vertex")]
    if not points:
        points = [face_centroid(face)]
    return min(_dot(point, axis) for point in points)


def _edge_signatures(face):
    """Firmas geométricas de las aristas de la cara (para detectar adyacencia)."""
    signatures = set()
    for edge in unique_subshapes(face, "edge"):
        centroid = [vertex_point(v) for v in unique_subshapes(edge, "vertex")]
        if not centroid:
            continue
        low = tuple(round(min(p[i] for p in centroid), 6) for i in range(3))
        high = tuple(round(max(p[i] for p in centroid), 6) for i in range(3))
        signatures.add((low, high))
    return signatures


def _bbox_of(points):
    if not points:
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    return (
        min(p[0] for p in points),
        min(p[1] for p in points),
        min(p[2] for p in points),
        max(p[0] for p in points),
        max(p[1] for p in points),
        max(p[2] for p in points),
    )


def _bbox_gap(a, b):
    """Distancia mínima entre dos cajas alineadas a ejes (cota inferior)."""
    total = 0.0
    for index in range(3):
        gap = max(b[index] - a[index + 3], a[index] - b[index + 3], 0.0)
        total += gap * gap
    return total ** 0.5


# ------------------------------------------------------ caras curvas -------


def _tessellate(shape, kernel=None, topo=None):
    """Teselación perezosa del shape (solo si hay caras curvas que analizar)."""
    from .stl import tessellate_shape

    return tessellate_shape(shape, kernel=kernel, topo=topo)


def _curved_overhang(tessellation, ref, axis, threshold):
    """Área y ángulo medio de los triángulos de `ref` que son overhang."""
    if tessellation is None:
        return None
    vertices = tessellation.vertices
    ids = tessellation.triangle_topo_ids or []
    area = 0.0
    normal_sum = [0.0, 0.0, 0.0]
    for index, (i, j, k) in enumerate(tessellation.triangles):
        if index >= len(ids) or ids[index] != ref:
            continue
        a = vertices[int(i)]
        b = vertices[int(j)]
        c = vertices[int(k)]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        cx = uy * vz - uz * vy
        cy = uz * vx - ux * vz
        cz = ux * vy - uy * vx
        length = (cx * cx + cy * cy + cz * cz) ** 0.5
        if length <= 0.0:
            continue
        normal = (cx / length, cy / length, cz / length)
        nd = _dot(normal, axis)
        if nd >= threshold:
            continue
        triangle_area = 0.5 * length
        area += triangle_area
        for component in range(3):
            normal_sum[component] += normal[component] * triangle_area
    if area <= 0.0:
        return None
    length = sum(value * value for value in normal_sum) ** 0.5
    if length <= 0.0:
        return None
    mean_normal = tuple(value / length for value in normal_sum)
    nd = _dot(mean_normal, axis)
    return {
        "area_mm2": area,
        "angle_deg": _overhang_angle_deg(nd),
        "normal": mean_normal,
    }


# -------------------------------------------------------- pared mínima -----


def _surface_distance(face_a, face_b):
    """Distancia mínima exacta entre dos caras (mm), o None si falla."""
    try:
        extrema = BRepExtrema_DistShapeShape(face_a, face_b)
        extrema.Perform()
        if not extrema.IsDone():
            return None
        return float(extrema.Value())
    except Exception:
        return None


def _wall_analysis(faces, refs, threshold):
    """Espesor mínimo medido y lista de paredes delgadas (pares enfrentados)."""
    records = []
    for face, ref in zip(faces, refs):
        normal = face_normal(face)
        if normal is None:
            continue
        points = [vertex_point(v) for v in unique_subshapes(face, "vertex")]
        records.append(
            {
                "face": face,
                "ref": ref,
                "normal": normal,
                "area": face_area(face),
                "bbox": _bbox_of(points),
                "edges": _edge_signatures(face),
            }
        )

    candidates = []
    for i in range(len(records)):
        first = records[i]
        for j in range(i + 1, len(records)):
            second = records[j]
            if _dot(first["normal"], second["normal"]) > _OPPOSITE_DOT:
                continue
            if first["edges"] & second["edges"]:
                continue  # caras adyacentes: no forman pared
            gap = _bbox_gap(first["bbox"], second["bbox"])
            candidates.append((gap, i, j))
    candidates.sort()

    best = None
    thin = []
    for gap, i, j in candidates:
        if best is not None and gap > threshold and gap > best:
            break
        distance = _surface_distance(records[i]["face"], records[j]["face"])
        if distance is None or distance <= _MIN_WALL_PAIR_DISTANCE:
            continue
        if best is None or distance < best:
            best = distance
        if distance < threshold:
            thin.append(
                {
                    "thickness_mm": distance,
                    "area_mm2": min(records[i]["area"], records[j]["area"]),
                    "face_ref": records[i]["ref"],
                    "face_refs": [records[i]["ref"], records[j]["ref"]],
                }
            )
    thin.sort(key=lambda entry: (entry["thickness_mm"], entry["face_ref"]))
    return best, thin


# --------------------------------------------------------------- check -----


def check(
    shape,
    min_wall_mm=DEFAULT_MIN_WALL_MM,
    max_overhang_deg=DEFAULT_MAX_OVERHANG_DEG,
    build_dir=(0.0, 0.0, 1.0),
    topo=None,
):
    """Chequea imprimibilidad de `shape` y devuelve el reporte (ver docstring)."""
    if shape is None:
        raise ValueError("shape nulo: no se puede chequear imprimibilidad")
    axis = _support_axis(build_dir)
    threshold = -math.sin(math.radians(float(max_overhang_deg)))
    wall_threshold = float(min_wall_mm)

    faces = unique_subshapes(shape, "face")
    refs = _face_refs(shape, faces, topo=topo)
    levels = [_lowest_level(face, axis) for face in faces]
    vertices = unique_subshapes(shape, "vertex")
    plate = min(_dot(vertex_point(v), axis) for v in vertices) if vertices else 0.0
    bbox = shape_bbox(shape)
    span = ((bbox[3] - bbox[0]) ** 2 + (bbox[4] - bbox[1]) ** 2 + (bbox[5] - bbox[2]) ** 2) ** 0.5
    plate_tol = max(_PLATE_TOL, 1e-6 * max(span, 1.0))

    overhangs = []
    bridges = []
    tessellation = None
    for face, ref, level in zip(faces, refs, levels):
        normal = face_normal(face)
        # apoyada en la placa = cara horizontal hacia abajo en la cota mínima
        on_plate = (
            normal is not None
            and level <= plate + plate_tol
            and _dot(normal, axis) <= -_HORIZONTAL_DOT
        )
        if normal is None:
            if tessellation is None:
                tessellation = _tessellate(shape, topo=topo)
            curved = _curved_overhang(tessellation, ref, axis, threshold)
            if curved is not None:
                curved["face_ref"] = ref
                overhangs.append(curved)
            continue
        nd = _dot(normal, axis)
        if on_plate:
            continue
        if nd < threshold:
            overhangs.append(
                {
                    "area_mm2": face_area(face),
                    "angle_deg": _overhang_angle_deg(nd),
                    "face_ref": ref,
                    "normal": normal,
                }
            )
        if nd <= -_HORIZONTAL_DOT:
            bridges.append(
                {
                    "area_mm2": face_area(face),
                    "z_mm": level - plate,
                    "face_ref": ref,
                }
            )

    overhangs.sort(key=lambda entry: (-entry["area_mm2"], entry["face_ref"]))
    bridges.sort(key=lambda entry: (-entry["area_mm2"], entry["face_ref"]))
    measured_min_wall, thin_walls = _wall_analysis(faces, refs, wall_threshold)
    return {
        "overhangs": overhangs,
        "min_wall_mm": measured_min_wall,
        "thin_walls": thin_walls,
        "bridges": bridges,
        "wall_threshold_mm": wall_threshold,
        "max_overhang_deg": float(max_overhang_deg),
        "build_dir": axis,
    }


#: Alias de `check`.
check_buildability = check
