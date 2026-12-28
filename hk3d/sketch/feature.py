# -*- coding: utf-8 -*-
"""Feature `"sketch"` del grafo de HK3D (S1) y perfil exterior cerrado del croquis (S2).

`SketchFeatureImpl` (type `"sketch"`) se registra en el registro global de
implementaciones al importar este módulo (`hk3d.core.graph.register_impl`).
`apply(ctx)` resuelve el croquis con `hk3d/sketch/solver.py` y devuelve:

    Result(shape=profile, feature_id=fid, type="sketch",
           meta={"profile": [...], "points": {id: (x, y)}, "dof": int,
                 "converged": bool})

`shape` es el contorno exterior cerrado (`list[(x, y)]`, `None` si el croquis no
está cerrado) para que el kernel lo consuma directo (`extrude_profile` acepta
una lista de puntos `(x, y)`). `sketch_profile(doc, feature_id)` devuelve ese
mismo contorno sin necesidad de kernel ni de recompute.

Los parámetros del croquis son `Sketch.to_dict()` (`plane`, `points`,
`entities`, `constraints`) más, opcionalmente, dimensiones numéricas de PRIMER
NIVEL en `params` (p. ej. `"w": "L/2"`): el núcleo las evalúa e incluye en la
firma de recompute, y las restricciones las referencian por nombre
(`{"type": "distance", "points": ["p0", "p1"], "value": "w"}`).

Depende de: hk3d/core/{errors,graph,model}.py, hk3d/sketch/entities.py y
hk3d/sketch/solver.py.
"""

import math

from ..core.errors import Hk3dError
from ..core.graph import register_impl
from ..core.model import Result
from .entities import Arc, Circle, Line, Nurbs, Sketch, Spline, arc_points
from .solver import solve

__all__ = ["SketchFeatureImpl", "closed_outer_contour", "sketch_profile"]

#: Tolerancia (mm) para fusionar puntos coincidentes al armar el contorno.
POINT_TOL = 1e-6
#: Segmentos usados para aproximar un círculo cuando el croquis es solo un círculo.
CIRCLE_SEGMENTS = 64
#: Área mínima (mm²) para aceptar un contorno.
AREA_TOL = 1e-9


# ------------------------------------------------------------- contorno -----



def _muestrear_spline_cerrada(spline, points, muestras=8):
    """Puntos de una `Spline` cerrada (Catmull-Rom, `muestras` por tramo)."""
    ids = [str(pid) for pid in getattr(spline, "points", [])]
    pts = [points[pid] for pid in ids if pid in points]
    n = len(pts)
    if n < 3:
        return [(float(p[0]), float(p[1])) for p in pts]
    salida = []
    for i in range(n):
        p0, p1, p2, p3 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        for s in range(muestras):
            t = float(s) / muestras
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * (2.0 * p1[0] + (-p0[0] + p2[0]) * t
                       + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3)
            y = 0.5 * (2.0 * p1[1] + (-p0[1] + p2[1]) * t
                       + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3)
            salida.append((float(x), float(y)))
    return salida

def _muestrear_nurbs_cerrada(curva, points, muestras=24):
    """Puntos de una `Nurbs` cerrada (M12, S4): control + primer punto de control.

    Con `closed` la curva vuelve al primer punto de control: se agrega ese punto
    al final del polígono de control (y su peso) para que la curva termine en el
    punto de partida, y se muestrea en `muestras` tramos uniformes de `t`.
    """
    from ..nurbs import nurbs_eval

    ids = [str(pid) for pid in getattr(curva, "control_points", [])]
    control = [points[pid] for pid in ids if pid in points]
    if len(control) < 2:
        return [(float(p[0]), float(p[1])) for p in control]
    pesos = list(getattr(curva, "weights", []) or [])
    if pesos and len(pesos) == len(control):
        pesos = pesos + [pesos[0]]
    else:
        pesos = None
    control = list(control) + [control[0]]
    grado = int(getattr(curva, "degree", 3))
    if len(control) < grado + 1:
        grado = max(1, len(control) - 1)
    salida = []
    for indice in range(muestras):
        t = float(indice) / muestras
        punto = nurbs_eval(control, grado, t, weights=pesos)
        salida.append((float(punto[0]), float(punto[1])))
    return salida


def _signed_area(nodes, loop):
    total = 0.0
    count = len(loop)
    for index in range(count):
        x1, y1 = nodes[loop[index]]
        x2, y2 = nodes[loop[(index + 1) % count]]
        total += x1 * y2 - x2 * y1
    return 0.5 * total


def _despike(loop):
    """Quita vértices en pico (`prev == next`), típicos de aristas colgantes."""
    nodes = list(loop)
    changed = True
    while changed and len(nodes) > 3:
        changed = False
        for index in range(len(nodes)):
            previous = nodes[(index - 1) % len(nodes)]
            following = nodes[(index + 1) % len(nodes)]
            if previous == following:
                del nodes[index]
                changed = True
                break
    return nodes


def _circle_profile(circle, points, radii):
    center = points.get(circle.center)
    if center is None:
        return []
    radius = radii.get(circle.id, circle.radius)
    cx, cy = center
    contour = []
    for index in range(CIRCLE_SEGMENTS):
        angle = 2.0 * math.pi * index / CIRCLE_SEGMENTS
        contour.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return contour


def closed_loops(sketch, points, radii=None, tol=POINT_TOL):
    """Contornos cerrados (CCW) del croquis, del de mayor área al menor.

    Arma el grafo de las `Line` del croquis fusionando los puntos que coinciden
    dentro de `tol` (las coincidencias ya resueltas por el solver) y recorre las
    caras del grafo plano; devuelve la cara de mayor área (sin repetir el primer
    punto). Si el croquis no tiene líneas y es un único círculo, lo aproxima con
    `CIRCLE_SEGMENTS` segmentos.
    """
    radii = dict(radii or {})
    nodes = []
    clusters = []

    def node_of(position):
        for index, reference in enumerate(clusters):
            if (
                abs(nodes[index][0] - position[0]) <= tol
                and abs(nodes[index][1] - position[1]) <= tol
            ):
                return index
        nodes.append((float(position[0]), float(position[1])))
        clusters.append(position)
        return len(nodes) - 1

    edges = []
    for entity in sketch.entities:
        if isinstance(entity, Line):
            first = points.get(entity.p1)
            second = points.get(entity.p2)
            if first is None or second is None:
                continue
            u = node_of(first)
            v = node_of(second)
            if u != v and (u, v) not in edges and (v, u) not in edges:
                edges.append((u, v))
        elif isinstance(entity, Arc):
            centro = points.get(str(entity.center))
            inicio = points.get(str(entity.start))
            fin = points.get(str(entity.end))
            if centro is None or inicio is None or fin is None:
                continue
            # 48 tramos por arco: el área del polígono queda dentro de 1e-3 mm² del sector.
            muestreo = arc_points(centro, inicio, fin, samples=48)
            nodos = [node_of(punto) for punto in muestreo]
            for indice in range(len(nodos) - 1):
                u, v = nodos[indice], nodos[indice + 1]
                if u != v and (u, v) not in edges and (v, u) not in edges:
                    edges.append((u, v))
        elif isinstance(entity, Nurbs) and getattr(entity, "closed", False):
            muestreo = _muestrear_nurbs_cerrada(entity, points)
            nodos = [node_of(punto) for punto in muestreo]
            for indice in range(len(nodos)):
                u, v = nodos[indice], nodos[(indice + 1) % len(nodos)]
                if u != v and (u, v) not in edges and (v, u) not in edges:
                    edges.append((u, v))
        elif isinstance(entity, Spline) and getattr(entity, "closed", False):
            muestreo = _muestrear_spline_cerrada(entity, points)
            nodos = [node_of(punto) for punto in muestreo]
            for indice in range(len(nodos)):
                u, v = nodos[indice], nodos[(indice + 1) % len(nodos)]
                if u != v and (u, v) not in edges and (v, u) not in edges:
                    edges.append((u, v))
    if not edges:
        curves = [e for e in sketch.entities if isinstance(e, Circle)]
        lines = [e for e in sketch.entities if isinstance(e, Line)]
        if len(curves) == 1 and not lines:
            return [_circle_profile(curves[0], points, radii)]
        return []

    adjacency = {}
    for index, (u, v) in enumerate(edges):
        adjacency.setdefault(u, []).append((index, v))
        adjacency.setdefault(v, []).append((index, u))

    def angle_of(node, other):
        return math.atan2(
            nodes[other][1] - nodes[node][1], nodes[other][0] - nodes[node][0]
        )

    ordered = {}
    for node, neighbours in adjacency.items():
        ordered[node] = sorted(neighbours, key=lambda item: angle_of(node, item[1]))

    def next_half_edge(edge_index, frm, to):
        neighbours = ordered.get(to) or []
        position = None
        for pos, (index, other) in enumerate(neighbours):
            if other == frm and index == edge_index:
                position = pos
                break
        if position is None:
            for pos, (index, other) in enumerate(neighbours):
                if other == frm:
                    position = pos
                    break
        if position is None:
            return None
        index, other = neighbours[(position - 1) % len(neighbours)]
        return (index, to, other)

    used = set()
    caras = []
    limit = 2 * len(edges) + 2
    for index, (u, v) in enumerate(edges):
        for a, b in ((u, v), (v, u)):
            if (index, b) in used:
                continue
            start = (index, a, b)
            loop = [a]
            current = start
            traced = []
            complete = False
            for _ in range(limit):
                traced.append((current[0], current[2]))
                loop.append(current[2])
                following = next_half_edge(current[0], current[1], current[2])
                if following is None:
                    break
                if following == start:
                    loop.pop()
                    complete = True
                    break
                current = following
            for key in traced:
                used.add(key)
            if not complete or len(loop) < 3:
                continue
            loop = _despike(loop)
            if len(loop) < 3:
                continue
            area = _signed_area(nodes, loop)
            if abs(area) > AREA_TOL:
                if area < 0.0:
                    loop = list(reversed(loop))
                caras.append((abs(area), loop))
    if not caras:
        return []
    caras.sort(key=lambda item: -item[0])
    loops = [
        [(float(nodes[i][0]), float(nodes[i][1])) for i in loop]
        for _area, loop in caras
    ]
    # Los círculos del croquis son contornos cerrados por sí mismos (huecos o islas).
    for entity in sketch.entities:
        if isinstance(entity, Circle):
            perfil_circulo = _circle_profile(entity, points, radii)
            if perfil_circulo:
                loops.append(perfil_circulo)
    loops.sort(key=lambda loop: -abs(_signed_area(loop, list(range(len(loop))))))
    # Dedupe: la cara exterior del grafo repite el mismo ciclo con signo opuesto.
    unicos, vistos = [], set()
    for loop in loops:
        cx = sum(p[0] for p in loop) / len(loop)
        cy = sum(p[1] for p in loop) / len(loop)
        clave = (round(abs(_signed_area(loop, list(range(len(loop))))), 4),
                 round(cx, 3), round(cy, 3))
        if clave in vistos:
            continue
        vistos.add(clave)
        unicos.append(loop)
    return unicos


def poligono_contiene(loop, punto):
    """True si `punto` cae dentro del polígono `loop` (ray casting)."""
    x, y = float(punto[0]), float(punto[1])
    dentro = False
    n = len(loop)
    for i in range(n):
        x1, y1 = loop[i]
        x2, y2 = loop[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xc = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xc:
                dentro = not dentro
    return dentro


def closed_outer_contour(sketch, points, radii=None, tol=POINT_TOL):
    """Contorno exterior cerrado (CCW) del croquis, o `[]` si no está cerrado."""
    loops = closed_loops(sketch, points, radii, tol)
    return loops[0] if loops else []


# -------------------------------------------------------------- feature -----


class SketchFeatureImpl(object):
    """Implementación de la feature `"sketch"` (ver docstring del módulo)."""

    type = "sketch"

    def apply(self, ctx):
        sketch = Sketch.from_dict(ctx.params)
        result = solve(
            sketch,
            values=ctx.params,
            parameters=getattr(ctx.doc, "parameters", None),
        )
        loops = []
        if result.converged:
            loops = closed_loops(sketch, result.points, result.radii)
        profile = loops[0] if loops else []
        shape = list(profile) if profile else None
        huecos = [
            loop for loop in loops[1:]
            if profile and poligono_contiene(profile, loop[0])
        ]
        plano = sketch.plane or {}
        normal = tuple(float(v) for v in (plano.get("normal") or (0.0, 0.0, 1.0)))
        origen = tuple(float(v) for v in (plano.get("origin") or (0.0, 0.0, 0.0)))
        x_axis = tuple(float(v) for v in (plano.get("x_axis") or (1.0, 0.0, 0.0)))
        en_xy = (
            max(abs(normal[0]), abs(normal[1]), abs(normal[2] - 1.0)) < 1e-9
            and max(abs(v) for v in origen) < 1e-9
        )
        if (huecos or not en_xy) and profile:
            # Cara en su plano: contorno exterior + huecos, ubicada en el plano
            # del croquis (XY por defecto; XZ/YZ/desplazado si el croquis lo pide).
            try:
                cara = ctx.kernel.make_face([profile] + huecos)
                if not en_xy:
                    cara = ctx.kernel.place(cara, origen, normal, x_axis)
                shape = cara
            except Exception:
                shape = list(profile) if profile else None
        meta = {
            "profile": profile,
            "loops": loops,
            "points": dict(result.points),
            "dof": int(result.dof),
            "converged": bool(result.converged),
        }
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta=meta,
        )


def sketch_profile(doc, feature_id):
    """Contorno exterior cerrado del croquis `feature_id` como `list[(x, y)]`.

    Devuelve una lista vacía si el croquis no está cerrado o si el solver no
    converge. No necesita kernel ni recompute: resuelve el croquis a partir de
    los `params` de la feature y de `doc.parameters`.
    """
    feature = doc.features.get(feature_id)
    if feature is None:
        raise Hk3dError("feature inexistente en el documento: %r" % (feature_id,))
    if getattr(feature, "type", None) != "sketch":
        raise Hk3dError(
            "la feature %r no es un croquis (type=%r)"
            % (feature_id, getattr(feature, "type", None))
        )
    sketch = Sketch.from_dict(feature.params)
    result = solve(
        sketch,
        values=feature.params,
        parameters=getattr(doc, "parameters", None),
    )
    if not result.converged:
        return []
    return closed_outer_contour(sketch, result.points, result.radii)


def sketch_loops(doc, feature_id):
    """Todos los contornos cerrados del croquis (exterior primero)."""
    feature = doc.features.get(feature_id)
    if feature is None:
        raise Hk3dError("feature inexistente en el documento: %r" % (feature_id,))
    if getattr(feature, "type", None) != "sketch":
        raise Hk3dError(
            "la feature %r no es un croquis (type=%r)"
            % (feature_id, getattr(feature, "type", None))
        )
    sketch = Sketch.from_dict(feature.params)
    result = solve(
        sketch,
        values=feature.params,
        parameters=getattr(doc, "parameters", None),
    )
    if not result.converged:
        return []
    return closed_loops(sketch, result.points, result.radii)


# Registro al importar el módulo (registry global de hk3d/core/graph.py).
SKETCH_IMPL = SketchFeatureImpl()
register_impl(SKETCH_IMPL)
