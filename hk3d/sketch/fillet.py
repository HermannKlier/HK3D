# -*- coding: utf-8 -*-
"""Redondeo (fillet) de esquinas del croquis (M13, S2).

`fillet_corner(points, line_a, line_b, radius)` calcula el arco tangente a dos
líneas que comparten un vértice:

- `V` es el punto común; `A` y `B` los otros extremos;
- `u` y `w` los vectores unitarios `V→A` y `V→B`; `θ` el ángulo entre ellos;
- la distancia de tangencia es `t = r / tan(θ/2)`, de modo que
  `tangent_a = V + u·t` y `tangent_b = V + w·t`;
- el centro queda sobre la bisectriz (`normalize(u + w)`) a `r / sin(θ/2)`.

Devuelve un dict con `center`, `tangent_a`, `tangent_b`, `distance` y el
vértice común (`vertex_id`). Lanza `Hk3dError` si el radio no es positivo, si las
líneas no comparten vértice, si son colineales/antiparalelas o si el radio no
entra en alguno de los dos brazos («radio demasiado grande»).
"""

import math

from ..core.errors import Hk3dError

__all__ = ["fillet_corner"]

#: Tolerancia geométrica (mm) para decidir colinealidad y vértice compartido.
_TOL = 1.0e-9


def _punto(points, pid, linea):
    if pid not in points:
        raise Hk3dError(
            "la línea %s referencia un punto inexistente: %s" % (linea, pid)
        )
    punto = points[pid]
    return (float(punto[0]), float(punto[1]))


def fillet_corner(points, line_a, line_b, radius):
    """Redondeo entre dos líneas que comparten un vértice (ver docstring del módulo)."""
    radio = float(radius)
    if not (radio > 0.0):
        raise Hk3dError("radio de redondeo inválido: %r (debe ser > 0)" % (radius,))
    if line_a.id == line_b.id:
        raise Hk3dError("el redondeo necesita dos líneas distintas")
    extremos_a = (str(line_a.p1), str(line_a.p2))
    extremos_b = (str(line_b.p1), str(line_b.p2))
    comunes = [pid for pid in extremos_a if pid in extremos_b]
    if not comunes:
        raise Hk3dError(
            "las líneas %s y %s no comparten un vértice: el redondeo necesita una esquina"
            % (line_a.id, line_b.id)
        )
    vertex_id = comunes[0]
    lejano_a = extremos_a[1] if extremos_a[0] == vertex_id else extremos_a[0]
    lejano_b = extremos_b[1] if extremos_b[0] == vertex_id else extremos_b[0]
    if lejano_a == lejano_b:
        raise Hk3dError(
            "las líneas %s y %s son la misma arista (mismos extremos)"
            % (line_a.id, line_b.id)
        )
    v = _punto(points, vertex_id, line_a.id)
    a = _punto(points, lejano_a, line_a.id)
    b = _punto(points, lejano_b, line_b.id)
    ux, uy = a[0] - v[0], a[1] - v[1]
    wx, wy = b[0] - v[0], b[1] - v[1]
    largo_a = math.hypot(ux, uy)
    largo_b = math.hypot(wx, wy)
    if largo_a <= _TOL or largo_b <= _TOL:
        raise Hk3dError(
            "el redondeo necesita líneas con largo: %s mide %.6g mm y %s mide %.6g mm"
            % (line_a.id, largo_a, line_b.id, largo_b)
        )
    ux, uy = ux / largo_a, uy / largo_a
    wx, wy = wx / largo_b, wy / largo_b
    cruz = ux * wy - uy * wx
    coseno = max(-1.0, min(1.0, ux * wx + uy * wy))
    if abs(cruz) <= _TOL:
        raise Hk3dError(
            "las líneas %s y %s son colineales: no forman una esquina que redondear"
            % (line_a.id, line_b.id)
        )
    theta = math.acos(coseno)
    if theta <= _TOL or theta >= math.pi - _TOL:
        raise Hk3dError(
            "ángulo inválido entre %s y %s para redondear (%.3f°)" % (line_a.id, line_b.id, math.degrees(theta))
        )
    tangencia = radio / math.tan(theta * 0.5)
    if tangencia > largo_a + _TOL or tangencia > largo_b + _TOL:
        raise Hk3dError(
            "radio demasiado grande para redondear %s y %s: pide %.6g mm de tangencia "
            "y los brazos miden %.6g y %.6g mm"
            % (line_a.id, line_b.id, tangencia, largo_a, largo_b)
        )
    bx, by = ux + wx, uy + wy
    largo_bisectriz = math.hypot(bx, by)
    if largo_bisectriz <= _TOL:
        raise Hk3dError(
            "las líneas %s y %s son antiparalelas: no hay esquina que redondear"
            % (line_a.id, line_b.id)
        )
    bx, by = bx / largo_bisectriz, by / largo_bisectriz
    distancia_centro = radio / math.sin(theta * 0.5)
    centro = (v[0] + bx * distancia_centro, v[1] + by * distancia_centro)
    tangente_a = (v[0] + ux * tangencia, v[1] + uy * tangencia)
    tangente_b = (v[0] + wx * tangencia, v[1] + wy * tangencia)
    return {
        "vertex_id": vertex_id,
        "far_a": lejano_a,
        "far_b": lejano_b,
        "center": centro,
        "tangent_a": tangente_a,
        "tangent_b": tangente_b,
        # Extremos nuevos de las líneas recortadas (contrato S2): son los
        # puntos de tangencia.
        "trimmed_a": tangente_a,
        "trimmed_b": tangente_b,
        "distance": tangencia,
        "radius": radio,
        "angle_deg": math.degrees(theta),
    }
