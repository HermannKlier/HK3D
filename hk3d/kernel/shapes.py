# -*- coding: utf-8 -*-
"""Formas y medidas de sub-formas OCCT (capa kernel).

Helpers de geometría sobre `TopoDS_Shape` (OCP) usados por el backend OCCT
(`hk3d/kernel/occ.py`) y por el naming persistente (`hk3d/core/topo_id.py`):
enumeración canónica de sub-formas, área/longitud, centro de masa, normal de
cara plana, caja envolvente, vértices de arista y teselación.

Depende solo de OCP (en proceso). Convención de unidades: mm y grados.
"""

from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence, Tuple

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopAbs import (
    TopAbs_COMPSOLID,
    TopAbs_COMPOUND,
    TopAbs_EDGE,
    TopAbs_FACE,
    TopAbs_SHELL,
    TopAbs_SOLID,
    TopAbs_VERTEX,
    TopAbs_WIRE,
)
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

Point = Tuple[float, float, float]
BBox = Tuple[float, float, float, float, float, float]

#: Nombres de `kind` aceptados por `unique_subshapes`.
_KIND_ENUM = {
    "face": TopAbs_FACE,
    "edge": TopAbs_EDGE,
    "vertex": TopAbs_VERTEX,
    "wire": TopAbs_WIRE,
    "shell": TopAbs_SHELL,
    "solid": TopAbs_SOLID,
}

_CAST = {
    "face": TopoDS.Face,
    "edge": TopoDS.Edge,
    "vertex": TopoDS.Vertex,
    "wire": TopoDS.Wire,
    "shell": TopoDS.Shell,
    "solid": TopoDS.Solid,
}


@dataclass
class Tessellation:
    """Teselación de un shape: vértices, triángulos y topo_id de origen.

    `vertices`: lista de (x, y, z) en mm.
    `triangles`: lista de (i, j, k) índices dentro de `vertices`.
    `triangle_topo_ids`: lista de str paralela a `triangles` con el topo_id de
    la cara de origen de cada triángulo.
    """

    vertices: List[Point] = field(default_factory=list)
    triangles: List[Tuple[int, int, int]] = field(default_factory=list)
    triangle_topo_ids: List[str] = field(default_factory=list)


# ------------------------------------------------------------ vectores ----


def point_distance(a: Sequence[float], b: Sequence[float]) -> float:
    """Distancia euclídea entre dos puntos de 3 coordenadas."""
    dx = float(a[0]) - float(b[0])
    dy = float(a[1]) - float(b[1])
    dz = float(a[2]) - float(b[2])
    return (dx * dx + dy * dy + dz * dz) ** 0.5


def normalize(vec: Sequence[float]) -> Point:
    """Vector unitario; lanza ValueError si el vector es nulo."""
    x, y, z = float(vec[0]), float(vec[1]), float(vec[2])
    norm = (x * x + y * y + z * z) ** 0.5
    if norm <= 0.0:
        raise ValueError("vector nulo: no se puede normalizar")
    return (x / norm, y / norm, z / norm)


def angle_between_deg(a: Sequence[float], b: Sequence[float]) -> float:
    """Ángulo (0..180°) entre dos vectores."""
    import math

    na, nb = normalize(a), normalize(b)
    dot = na[0] * nb[0] + na[1] * nb[1] + na[2] * nb[2]
    dot = max(-1.0, min(1.0, dot))
    return math.degrees(math.acos(dot))


# -------------------------------------------------------- sub-formas -------


def unique_subshapes(shape, kind: str, canonical: bool = True):
    """Sub-formas únicas de `shape` del tipo pedido (sin duplicados OCCT).

    `kind` en {"face", "edge", "vertex", "wire", "shell", "solid"}. Con
    `canonical=True` (por defecto) el resultado se ordena por clave geométrica
    (tipo, medida, centroide, caja), de modo que el orden y los índices no
    dependen del orden de memoria ni del proceso.
    """
    if kind not in _KIND_ENUM:
        raise ValueError("kind desconocido: %r" % (kind,))
    if shape is None:
        return []
    cast = _CAST[kind]
    found = []
    explorer = TopExp_Explorer(shape, _KIND_ENUM[kind])
    while explorer.More():
        subshape = cast(explorer.Current())
        if not any(subshape.IsSame(other) for other in found):
            found.append(subshape)
        explorer.Next()
    if canonical:
        found.sort(key=lambda sub: _canonical_key(sub, kind))
    return found


def _canonical_key(subshape, kind: str):
    if kind == "face":
        return (
            surface_form(subshape),
            round(face_area(subshape), 6),
            _rounded(face_centroid(subshape)),
            _rounded(shape_bbox(subshape)),
        )
    if kind == "edge":
        try:
            form = curve_form(subshape)
        except Exception:
            form = "unknown"
        return (
            form,
            round(edge_length(subshape), 6),
            _rounded(edge_centroid(subshape)),
            _rounded(shape_bbox(subshape)),
        )
    if kind == "vertex":
        return _rounded(vertex_point(subshape))
    return _rounded(shape_bbox(subshape))


def _rounded(point: Sequence[float], digits: int = 6) -> Tuple[float, ...]:
    return tuple(round(float(value), digits) for value in point)


# ------------------------------------------------------------- caras ------


def as_face(shape):
    """Devuelve el `TopoDS_Face` del shape (castea si hace falta)."""
    try:
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopoDS import TopoDS

        if hasattr(shape, "ShapeType") and shape.ShapeType() == TopAbs_FACE:
            try:
                return TopoDS.Face(shape)
            except Exception:
                return shape
    except Exception:
        pass
    return shape


def surface_form(face) -> str:
    """Tipo de superficie de una cara: 'plane', 'cylinder', 'cone', ..."""
    adaptor = BRepAdaptor_Surface(as_face(face))
    name = adaptor.GetType().name
    if name.startswith("GeomAbs_"):
        name = name[len("GeomAbs_"):]
    return name.lower()


def face_area(face) -> float:
    """Área de la cara en mm²."""
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return float(props.Mass())


def face_centroid(face) -> Point:
    """Centro de masa (centroide) de la cara en mm."""
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    center = props.CentreOfMass()
    return (float(center.X()), float(center.Y()), float(center.Z()))


def face_normal(face) -> Optional[Point]:
    """Normal exterior unitaria de una cara plana; None si no es plana.

    Para caras curvas la normal no es constante y no se usa como firma.
    """
    face = as_face(face)
    adaptor = BRepAdaptor_Surface(face)
    if surface_form(face) != "plane":
        return None
    direction = adaptor.Plane().Axis().Direction()
    normal = (float(direction.X()), float(direction.Y()), float(direction.Z()))
    if face.Orientation() == TopAbs_REVERSED:
        normal = (-normal[0], -normal[1], -normal[2])
    return normal


# ------------------------------------------------------------ aristas -----


def curve_form(edge) -> str:
    """Tipo de curva de una arista: 'line', 'circle', 'bsplinecurve', ..."""
    adaptor = BRepAdaptor_Curve(edge)
    name = adaptor.GetType().name
    if name.startswith("GeomAbs_"):
        name = name[len("GeomAbs_"):]
    return name.lower()


def edge_length(edge) -> float:
    """Longitud de la arista en mm."""
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge, props)
    return float(props.Mass())


def edge_centroid(edge) -> Point:
    """Centro de masa de la arista en mm."""
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge, props)
    center = props.CentreOfMass()
    return (float(center.X()), float(center.Y()), float(center.Z()))


def edge_endpoints(edge) -> Tuple[Point, Point]:
    """Puntos extremos (inicio, fin) de la arista, en el sentido de la curva."""
    from OCP.TopExp import TopExp

    first = TopExp.FirstVertex_s(edge)
    last = TopExp.LastVertex_s(edge)
    return (vertex_point(first), vertex_point(last))


def edge_curve_points(edge, fractions: Sequence[float] = (0.0, 0.5, 1.0)) -> List[Point]:
    """Puntos de la arista en fracciones de su parámetro (por defecto extremos y medio)."""
    adaptor = BRepAdaptor_Curve(edge)
    first, last = adaptor.FirstParameter(), adaptor.LastParameter()
    points = []
    for fraction in fractions:
        param = first + (last - first) * float(fraction)
        point = adaptor.Value(param)
        points.append((float(point.X()), float(point.Y()), float(point.Z())))
    return points


# ---------------------------------------------------------- vértices ------


def vertex_point(vertex) -> Point:
    """Coordenadas del vértice en mm."""
    point = BRep_Tool.Pnt_s(vertex)
    return (float(point.X()), float(point.Y()), float(point.Z()))


# ------------------------------------------------------ propiedades --------


def shape_bbox(shape) -> BBox:
    """Caja envolvente alineada a ejes: (xmin, ymin, zmin, xmax, ymax, zmax).

    Usa la caja óptima de la geometría exacta (no la triangulación), de modo que
    el resultado no cambie según el shape esté teselado o no.
    """
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    return (
        float(box.GetXMin()),
        float(box.GetYMin()),
        float(box.GetZMin()),
        float(box.GetXMax()),
        float(box.GetYMax()),
        float(box.GetZMax()),
    )


#: Nombre legible de cada tipo topológico de OCCT.
_TOPABS_NAMES = {
    TopAbs_SOLID: "solid",
    TopAbs_SHELL: "shell",
    TopAbs_FACE: "face",
    TopAbs_WIRE: "wire",
    TopAbs_EDGE: "edge",
    TopAbs_VERTEX: "vertex",
    TopAbs_COMPOUND: "compound",
    TopAbs_COMPSOLID: "compsolid",
}


def shape_kind(shape) -> str:
    """Tipo topológico del shape: "solid", "shell", "face", "compound", ...

    Distingue una lámina abierta (``"shell"``/``"face"``) de un sólido: el
    "volumen" de GProp sobre una lámina abierta no es cero, así que no sirve
    para distinguirlos.
    """
    shape_type = getattr(shape, "ShapeType", None)
    if shape_type is None:
        raise TypeError("shape_kind espera una forma del kernel, no %r" % (type(shape),))
    return _TOPABS_NAMES.get(shape_type(), "other")


def shape_volume(shape) -> float:
    """Volumen en mm³ (siempre positivo; 0 para formas sin sólidos)."""
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return abs(float(props.Mass()))


def shape_area(shape) -> float:
    """Área total de las caras del shape en mm²."""
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    return float(props.Mass())


def shape_center_of_mass(shape) -> Point:
    """Centro de volumen del shape en mm."""
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    center = props.CentreOfMass()
    return (float(center.X()), float(center.Y()), float(center.Z()))


def bbox_contains(outer: Sequence[float], inner: Sequence[float], tol: float = 1e-6) -> bool:
    """True si la caja `outer` contiene a `inner` con tolerancia `tol` (mm)."""
    return (
        outer[0] - tol <= inner[0]
        and outer[1] - tol <= inner[1]
        and outer[2] - tol <= inner[2]
        and outer[3] + tol >= inner[3]
        and outer[4] + tol >= inner[4]
        and outer[5] + tol >= inner[5]
    )
