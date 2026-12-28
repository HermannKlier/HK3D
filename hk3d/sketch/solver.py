# -*- coding: utf-8 -*-
"""Solver de restricciones 2D del croquis con Jacobiano analítico (S2).

Resuelve un croquis (`hk3d/sketch/entities.py::Sketch`) con
`scipy.optimize.least_squares` (método *trust-region reflective*) usando un
Jacobiano **analítico**: cada restricción provee su vector de residuos y la
matriz de derivadas parciales respecto de las variables libres
(`Constraint.residuals(x)` y `Constraint.jacobian(x)`); el solver nunca aproxima
derivadas por diferencias finitas.

Variables del sistema (`SketchSystem`): las coordenadas `(x, y)` de cada
`Point` con `fixed=False` (los puntos fijos son constantes: sus derivadas se
descartan) y el radio de cada `Circle`. Un `Arc` aporta su ecuación implícita de
consistencia `|start-centro| = |end-centro|` y su radio se mide sobre `start`.

Restricciones soportadas (lista cerrada de 11, `CONSTRAINT_TYPES`). Cada una es
un `dict` serializable; `points`/`entities` son **ids** (nunca índices):

    coincident     {"type": "coincident", "points": ["a", "b"]}
    horizontal     {"type": "horizontal", "points": ["a", "b"]}      (o "entity": "L1")
    vertical       {"type": "vertical", "points": ["a", "b"]}        (o "entity": "L1")
    parallel       {"type": "parallel", "entities": ["L1", "L2"]}     (o 4 puntos)
    perpendicular  {"type": "perpendicular", "entities": ["L1", "L2"]}
    tangent        {"type": "tangent", "entities": ["L1", "K1"]}      (línea-círculo/arco o círculo-círculo)
    distance       {"type": "distance", "points": ["a", "b"], "value": 40.0}
    angle          {"type": "angle", "entities": ["L1", "L2"], "value": 60.0}   (grados)
    radius         {"type": "radius", "entity": "K1", "value": 5.0}
    equal          {"type": "equal", "entities": ["L1", "L2"]}        (largos o radios)
    symmetric      {"type": "symmetric", "points": ["a", "b"], "axis": "AX"}    (o "points": [a, b, u, v])

Resolución de `value`: puede ser un número, el nombre de una dimensión de primer
nivel de `values` (los `params` evaluados de la feature, que el núcleo incluye
en la firma de recompute) o una expresión evaluada contra `parameters` (los
`Document.parameters`); `value_param` nombra la dimensión explícitamente.

`dof` = variables libres − rango del Jacobiano en la solución. Si el conjunto es
inconsistente (`residual_norm > RESIDUAL_TOL`), `converged` es `False`,
`conflicts` lista los ids de las restricciones violadas y `points`/`radii`
devuelven la geometría **de entrada** (no se escribe geometría parcial).

Depende de: numpy, scipy (`least_squares`), hk3d/core/{errors,parameters}.py y
hk3d/sketch/entities.py.
"""

import math

import numpy as np
from scipy.optimize import least_squares

from ..core.errors import Hk3dError
from ..core.parameters import evaluate
from .entities import Arc, Circle, Line, Sketch

__all__ = [
    "CONFLICT_TOL",
    "CONSTRAINT_TYPES",
    "RESIDUAL_TOL",
    "SketchSystem",
    "SolveResult",
    "resolve_value",
    "solve",
]

#: Tolerancia de convergencia: norma L2 del vector de residuos (mm o rad).
RESIDUAL_TOL = 1e-9
#: Residuo por restricción por encima de esto se reporta como conflicto.
CONFLICT_TOL = 1e-6

_EPS = 1e-12

#: Tipos de restricción soportados (lista cerrada de M3).
CONSTRAINT_TYPES = (
    "coincident",
    "horizontal",
    "vertical",
    "parallel",
    "perpendicular",
    "tangent",
    "distance",
    "angle",
    "radius",
    "equal",
    "symmetric",
)


# ------------------------------------------------------- valores/expresiones -


def _as_number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Hk3dError("valor no numérico para %s: %r" % (label, value))
    number = float(value)
    if math.isnan(number) or math.isinf(number):
        raise Hk3dError("valor no finito para %s: %r" % (label, value))
    return number


def _resolve_scalar(value, values=None, parameters=None):
    """Convierte número / nombre de dimensión / expresión en float."""
    if isinstance(value, bool):
        raise Hk3dError("valor de restricción inválido (bool): %r" % (value,))
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        if values and value in values:
            inner = values[value]
            if isinstance(inner, (int, float)) and not isinstance(inner, bool):
                return float(inner)
            if isinstance(inner, str):
                return evaluate(inner, parameters or {})
            raise Hk3dError("dimensión '%s' con valor no numérico: %r" % (value, inner))
        return evaluate(value, parameters or {})
    raise Hk3dError("valor de restricción inválido: %r" % (value,))


def resolve_value(spec, values=None, parameters=None):
    """Resuelve el `value` numérico de una restricción (número, dimensión o expresión)."""
    if not isinstance(spec, dict):
        raise Hk3dError("restricción inválida (se esperaba dict): %r" % (spec,))
    if spec.get("value_param") is not None:
        name = str(spec["value_param"])
        if not values or name not in values:
            raise Hk3dError("dimensión inexistente en el croquis: %r" % (name,))
        return _as_number(
            _resolve_scalar(values[name], values, parameters), "value_param '%s'" % name
        )
    if "value" not in spec:
        raise Hk3dError("restricción sin 'value': %r" % (spec,))
    return _as_number(
        _resolve_scalar(spec["value"], values, parameters),
        "value de la restricción '%s'" % (spec.get("id"),),
    )


# ------------------------------------------------------------ restricciones --


class Constraint(object):
    """Restricción 2D: residuo y derivadas parciales analíticas."""

    #: tipo de restricción (uno de CONSTRAINT_TYPES) o None si es interna.
    type = None
    #: cantidad de ecuaciones (residuos) que aporta.
    SIZE = 0

    def __init__(self, cid, system):
        self.id = str(cid)
        self.system = system

    def _eval(self, x):
        """Devuelve `(residuos, gradientes)`: gradientes[i] = {columna: ∂r_i/∂x_col}."""
        raise NotImplementedError

    def residuals(self, x):
        """Vector de residuos evaluado en `x` (numpy, `SIZE` componentes)."""
        return np.asarray(self._eval(x)[0], dtype=float)

    def gradients(self, x):
        """Gradientes por fila: lista de dicts `{columna: derivada parcial}`."""
        return self._eval(x)[1]

    def jacobian(self, x):
        """Jacobiano denso `(SIZE, n_vars)` con derivadas parciales analíticas."""
        return self.system.dense_from_grads(self._eval(x)[1])

    def __repr__(self):
        return "%s(id=%r)" % (type(self).__name__, self.id)


class Coincident(Constraint):
    """Dos puntos en la misma posición (2 ecuaciones)."""

    type = "coincident"
    SIZE = 2

    def __init__(self, cid, system, a, b):
        Constraint.__init__(self, cid, system)
        self.a = a
        self.b = b

    def _eval(self, x):
        s = self.system
        ax, ay = s.point_xy(x, self.a)
        bx, by = s.point_xy(x, self.b)
        gx, gy = {}, {}
        s.accum_pair(gx, self.a, self.b, -1.0, 0.0)
        s.accum_pair(gy, self.a, self.b, 0.0, -1.0)
        return [ax - bx, ay - by], [gx, gy]


class Horizontal(Constraint):
    """Segmento horizontal: `ay - by = 0`."""

    type = "horizontal"
    SIZE = 1

    def __init__(self, cid, system, a, b):
        Constraint.__init__(self, cid, system)
        self.a = a
        self.b = b

    def _eval(self, x):
        s = self.system
        ax, ay = s.point_xy(x, self.a)
        bx, by = s.point_xy(x, self.b)
        row = {}
        s.accum_pair(row, self.a, self.b, 0.0, -1.0)
        return [ay - by], [row]


class Vertical(Constraint):
    """Segmento vertical: `ax - bx = 0`."""

    type = "vertical"
    SIZE = 1

    def __init__(self, cid, system, a, b):
        Constraint.__init__(self, cid, system)
        self.a = a
        self.b = b

    def _eval(self, x):
        s = self.system
        ax, ay = s.point_xy(x, self.a)
        bx, by = s.point_xy(x, self.b)
        row = {}
        s.accum_pair(row, self.a, self.b, -1.0, 0.0)
        return [ax - bx], [row]


class Parallel(Constraint):
    """Dos rectas paralelas: `sin(θ) = cross(d1, d2) / (|d1| |d2|) = 0`."""

    type = "parallel"
    SIZE = 1

    def __init__(self, cid, system, first, second):
        Constraint.__init__(self, cid, system)
        self.first = first
        self.second = second

    def _eval(self, x):
        s = self.system
        d1x, d1y = s.direction(x, self.first)
        d2x, d2y = s.direction(x, self.second)
        n = d1x * d2y - d1y * d2x
        l1 = math.hypot(d1x, d1y)
        l2 = math.hypot(d2x, d2y)
        if l1 < _EPS or l2 < _EPS:
            r = n
            gd1x, gd1y, gd2x, gd2y = d2y, -d2x, -d1y, d1x
        else:
            den = l1 * l2
            r = n / den
            gd1x = d2y / den - r * d1x / (l1 * l1)
            gd1y = -d2x / den - r * d1y / (l1 * l1)
            gd2x = -d1y / den - r * d2x / (l2 * l2)
            gd2y = d1x / den - r * d2y / (l2 * l2)
        row = {}
        s.accum_pair(row, self.first[0], self.first[1], gd1x, gd1y)
        s.accum_pair(row, self.second[0], self.second[1], gd2x, gd2y)
        return [r], [row]


class Perpendicular(Constraint):
    """Dos rectas perpendiculares: `cos(θ) = dot(d1, d2) / (|d1| |d2|) = 0`."""

    type = "perpendicular"
    SIZE = 1

    def __init__(self, cid, system, first, second):
        Constraint.__init__(self, cid, system)
        self.first = first
        self.second = second

    def _eval(self, x):
        s = self.system
        d1x, d1y = s.direction(x, self.first)
        d2x, d2y = s.direction(x, self.second)
        n = d1x * d2x + d1y * d2y
        l1 = math.hypot(d1x, d1y)
        l2 = math.hypot(d2x, d2y)
        if l1 < _EPS or l2 < _EPS:
            r = n
            gd1x, gd1y, gd2x, gd2y = d2x, d2y, d1x, d1y
        else:
            den = l1 * l2
            r = n / den
            gd1x = d2x / den - r * d1x / (l1 * l1)
            gd1y = d2y / den - r * d1y / (l1 * l1)
            gd2x = d1x / den - r * d2x / (l2 * l2)
            gd2y = d1y / den - r * d2y / (l2 * l2)
        row = {}
        s.accum_pair(row, self.first[0], self.first[1], gd1x, gd1y)
        s.accum_pair(row, self.second[0], self.second[1], gd2x, gd2y)
        return [r], [row]


class Angle(Constraint):
    """Ángulo entre dos rectas: `atan2(cross, dot) - value_rad = 0` (radianes)."""

    type = "angle"
    SIZE = 1

    def __init__(self, cid, system, first, second, value_rad):
        Constraint.__init__(self, cid, system)
        self.first = first
        self.second = second
        self.value = float(value_rad)

    def _eval(self, x):
        s = self.system
        d1x, d1y = s.direction(x, self.first)
        d2x, d2y = s.direction(x, self.second)
        cross = d1x * d2y - d1y * d2x
        dot = d1x * d2x + d1y * d2y
        theta = math.atan2(cross, dot)
        r = theta - self.value
        den = dot * dot + cross * cross
        if den < _EPS:
            gd1x = gd1y = gd2x = gd2y = 0.0
        else:
            gd1x = (dot * d2y - cross * d2x) / den
            gd1y = (dot * (-d2x) - cross * d2y) / den
            gd2x = (dot * (-d1y) - cross * d1x) / den
            gd2y = (dot * d1x - cross * d1y) / den
        row = {}
        s.accum_pair(row, self.first[0], self.first[1], gd1x, gd1y)
        s.accum_pair(row, self.second[0], self.second[1], gd2x, gd2y)
        return [r], [row]


class Distance(Constraint):
    """Distancia entre dos puntos: `|b - a| - value = 0`."""

    type = "distance"
    SIZE = 1

    def __init__(self, cid, system, a, b, value):
        Constraint.__init__(self, cid, system)
        self.a = a
        self.b = b
        self.value = float(value)

    def _eval(self, x):
        s = self.system
        length, grads = s.segment(self.a, self.b, x)
        return [length - self.value], [grads]


class Radius(Constraint):
    """Radio de un círculo o arco: `R - value = 0`."""

    type = "radius"
    SIZE = 1

    def __init__(self, cid, system, entity, value):
        Constraint.__init__(self, cid, system)
        self.entity = entity
        self.value = float(value)

    def _eval(self, x):
        radius, grads = self.system.radius(self.entity, x)
        return [radius - self.value], [grads]


class Equal(Constraint):
    """Igualdad: largos de dos líneas (o radios de dos círculos/arcos)."""

    type = "equal"
    SIZE = 1

    def __init__(self, cid, system, first, second):
        Constraint.__init__(self, cid, system)
        self.first = first
        self.second = second

    def _eval(self, x):
        s = self.system
        a = s.resolve_measure(self.first)
        b = s.resolve_measure(self.second)
        if a[0] != b[0]:
            raise Hk3dError(
                "la restricción '%s' (equal) necesita dos medidas del mismo tipo "
                "(dos largos o dos radios)" % (self.id,)
            )
        if a[0] == "length":
            len_a, grad_a = s.segment(a[1][0], a[1][1], x)
            len_b, grad_b = s.segment(b[1][0], b[1][1], x)
        else:
            len_a, grad_a = s.radius(a[1], x)
            len_b, grad_b = s.radius(b[1], x)
        row = dict((col, val) for col, val in grad_a.items())
        for col, val in grad_b.items():
            row[col] = row.get(col, 0.0) - val
        return [len_a - len_b], [row]


class Tangent(Constraint):
    """Tangencia entre línea y círculo/arco, o entre dos círculos/arcos."""

    type = "tangent"
    SIZE = 1

    def __init__(self, cid, system, first, second):
        Constraint.__init__(self, cid, system)
        self.first = first
        self.second = second

    def _eval(self, x):
        s = self.system
        a = s.resolve_tangent_operand(self.first)
        b = s.resolve_tangent_operand(self.second)
        if a[0] == "line" and b[0] == "line":
            raise Hk3dError(
                "la restricción '%s' (tangent) no admite dos líneas" % (self.id,)
            )
        if a[0] == "circle" and b[0] == "circle":
            return self._circle_circle(x, a[1], b[1])
        if a[0] == "line":
            line, circle = a[1], b[1]
        else:
            line, circle = b[1], a[1]
        signed, grads = s.signed_distance(x, line[0], line[1], circle.center)
        radius, radius_grads = s.radius(circle, x)
        sign = 1.0 if signed >= 0.0 else -1.0
        row = dict((col, sign * val) for col, val in grads.items())
        for col, val in radius_grads.items():
            row[col] = row.get(col, 0.0) - val
        return [abs(signed) - radius], [row]

    def _circle_circle(self, x, first, second):
        s = self.system
        distance, grads = s.segment(first.center, second.center, x)
        r1, g1 = s.radius(first, x)
        r2, g2 = s.radius(second, x)
        external = r1 + r2
        internal = abs(r1 - r2)
        row = dict((col, val) for col, val in grads.items())
        if abs(distance - external) <= abs(distance - internal):
            # tangencia exterior: dist = R1 + R2
            target = external
            sign1, sign2 = 1.0, 1.0
        else:
            # tangencia interior: dist = |R1 - R2|
            target = internal
            sign = 1.0 if r1 >= r2 else -1.0
            sign1, sign2 = sign, -sign
        for col, val in g1.items():
            row[col] = row.get(col, 0.0) - sign1 * val
        for col, val in g2.items():
            row[col] = row.get(col, 0.0) - sign2 * val
        return [distance - target], [row]


class Symmetric(Constraint):
    """Dos puntos simétricos respecto de una recta (2 ecuaciones)."""

    type = "symmetric"
    SIZE = 2

    def __init__(self, cid, system, a, b, u, v):
        Constraint.__init__(self, cid, system)
        self.a = a
        self.b = b
        self.u = u
        self.v = v

    def _eval(self, x):
        s = self.system
        ax, ay = s.point_xy(x, self.a)
        bx, by = s.point_xy(x, self.b)
        ux, uy = s.point_xy(x, self.u)
        vx, vy = s.point_xy(x, self.v)
        dx = vx - ux
        dy = vy - uy
        length = math.hypot(dx, dy)
        # 1) el punto medio (a+b)/2 cae sobre el eje
        mx = 0.5 * (ax + bx)
        my = 0.5 * (ay + by)
        wx = mx - ux
        wy = my - uy
        cross = dx * wy - dy * wx
        if length < _EPS:
            r0 = cross
            row0 = {}
            s.accum_pair(row0, self.u, self.v, wy, -wx)
        else:
            r0 = cross / length
            gdx = wy / length - r0 * dx / (length * length)
            gdy = -wx / length - r0 * dy / (length * length)
            gwx = -dy / length
            gwy = dx / length
            row0 = {}
            s.accum_pair(row0, self.u, self.v, gdx, gdy)
            s.accum(row0, self.a, 0.5 * gwx, 0.5 * gwy)
            s.accum(row0, self.b, 0.5 * gwx, 0.5 * gwy)
            s.accum(row0, self.u, -gwx, -gwy)
        # 2) el segmento a-b es perpendicular al eje: dot(d, b - a)/|d| = 0
        ex = bx - ax
        ey = by - ay
        dot = dx * ex + dy * ey
        if length < _EPS:
            r1 = dot
            row1 = {}
            s.accum_pair(row1, self.u, self.v, ex, ey)
            s.accum_pair(row1, self.a, self.b, dx, dy)
        else:
            r1 = dot / length
            gdx = ex / length - r1 * dx / (length * length)
            gdy = ey / length - r1 * dy / (length * length)
            gex = dx / length
            gey = dy / length
            row1 = {}
            s.accum_pair(row1, self.u, self.v, gdx, gdy)
            s.accum_pair(row1, self.a, self.b, gex, gey)
        return [r0, r1], [row0, row1]


class ArcConsistency(Constraint):
    """Ecuación implícita de un arco: `|start-centro| = |end-centro|`."""

    type = None
    SIZE = 1

    def __init__(self, cid, system, arc):
        Constraint.__init__(self, cid, system)
        self.arc = arc

    def _eval(self, x):
        s = self.system
        len_start, grad_start = s.segment(self.arc.start, self.arc.center, x)
        len_end, grad_end = s.segment(self.arc.end, self.arc.center, x)
        row = dict((col, val) for col, val in grad_start.items())
        for col, val in grad_end.items():
            row[col] = row.get(col, 0.0) - val
        return [len_start - len_end], [row]


_CLASSES = {
    "coincident": Coincident,
    "horizontal": Horizontal,
    "vertical": Vertical,
    "parallel": Parallel,
    "perpendicular": Perpendicular,
    "tangent": Tangent,
    "distance": Distance,
    "angle": Angle,
    "radius": Radius,
    "equal": Equal,
    "symmetric": Symmetric,
}


# --------------------------------------------------------------- sistema ----


class SketchSystem(object):
    """Modelo numérico del croquis: variables libres, restricciones y Jacobiano.

    `values` son los `params` evaluados de la feature (dimensiones de primer
    nivel) y `parameters` los `Document.parameters` usados para evaluar
    expresiones de dimensión.
    """

    def __init__(self, sketch, values=None, parameters=None):
        sketch.validate()
        self.sketch = sketch
        self.values = dict(values or {})
        self.parameters = dict(parameters or {})
        self._points = sketch.point_map()
        self._entities = sketch.entity_map()
        self._index = {}  # id de punto libre -> columna de x (y = col + 1)
        self._fixed = {}  # id de punto fijo -> (x, y)
        self._radius_index = {}  # id de círculo -> columna del radio
        column = 0
        for point in sketch.points:
            if point.fixed:
                self._fixed[str(point.id)] = (float(point.x), float(point.y))
            else:
                self._index[str(point.id)] = column
                column += 2
        for entity in sketch.entities:
            if isinstance(entity, Circle):
                self._radius_index[str(entity.id)] = column
                column += 1
        self.n_vars = column
        self.constraints = []
        for position, spec in enumerate(sketch.constraints):
            self.constraints.append(self._build(spec, position))
        for entity in sketch.entities:
            if isinstance(entity, Arc):
                self.constraints.append(
                    ArcConsistency("arc:%s" % entity.id, self, entity)
                )

    # ------------------------------------------------------------ consultas --

    def constraint(self, cid):
        """Restricción por id (útil para inspeccionar residuos y derivadas)."""
        for item in self.constraints:
            if item.id == str(cid):
                return item
        raise KeyError(cid)

    def entity(self, eid):
        entity = self._entities.get(str(eid))
        if entity is None:
            raise Hk3dError("entidad inexistente en el croquis: %r" % (eid,))
        return entity

    def point_xy(self, x, pid):
        """Coordenadas actuales de un punto (fijo o variable)."""
        index = self._index.get(str(pid))
        if index is not None:
            return (float(x[index]), float(x[index + 1]))
        fixed = self._fixed.get(str(pid))
        if fixed is not None:
            return fixed
        raise Hk3dError("punto inexistente en el croquis: %r" % (pid,))

    def accum(self, row, pid, ddx, ddy):
        """Suma `(ddx, ddy)` a la fila `row` ({columna: derivada}) para el punto `pid`."""
        index = self._index.get(str(pid))
        if index is None:
            return
        if ddx:
            row[index] = row.get(index, 0.0) + float(ddx)
        if ddy:
            row[index + 1] = row.get(index + 1, 0.0) + float(ddy)

    def accum_pair(self, row, p1, p2, ddx, ddy):
        """Suma a `row` las derivadas de `f(P2 - P1)` con `∂f/∂d = (ddx, ddy)`."""
        self.accum(row, p1, -ddx, -ddy)
        self.accum(row, p2, ddx, ddy)

    def direction(self, x, line):
        """Vector director `P2 - P1` del par de puntos `line`."""
        x1, y1 = self.point_xy(x, line[0])
        x2, y2 = self.point_xy(x, line[1])
        return (x2 - x1, y2 - y1)

    def segment(self, p1, p2, x):
        """Devuelve `(largo, {columna: derivada})` del segmento `p1 -> p2`."""
        x1, y1 = self.point_xy(x, p1)
        x2, y2 = self.point_xy(x, p2)
        dx = x2 - x1
        dy = y2 - y1
        length = math.hypot(dx, dy)
        if length < _EPS:
            ux, uy = 1.0, 0.0
        else:
            ux, uy = dx / length, dy / length
        row = {}
        self.accum_pair(row, p1, p2, ux, uy)
        return length, row

    def radius(self, entity, x):
        """Devuelve `(radio, {columna: derivada})` de un círculo o arco."""
        if isinstance(entity, Circle):
            column = self._radius_index[str(entity.id)]
            return float(x[column]), {column: 1.0}
        if isinstance(entity, Arc):
            return self.segment(entity.start, entity.center, x)
        raise Hk3dError(
            "la entidad '%s' no tiene radio (se esperaba círculo o arco)"
            % (getattr(entity, "id", entity),)
        )

    def resolve_measure(self, ref):
        """Medida de una referencia: `("length", (p1, p2))` o `("radius", entidad)`."""
        entity = self.entity(ref)
        if isinstance(entity, Line):
            return ("length", (entity.p1, entity.p2))
        if isinstance(entity, (Circle, Arc)):
            return ("radius", entity)
        raise Hk3dError("entidad sin medida comparable: %r" % (ref,))

    def resolve_tangent_operand(self, ref):
        """Operando de tangencia: `("line", (p1, p2))` o `("circle", entidad)`."""
        if isinstance(ref, tuple) and len(ref) == 2:
            return ("line", ref)
        entity = self.entity(ref) if isinstance(ref, str) else ref
        if isinstance(entity, Line):
            return ("line", (entity.p1, entity.p2))
        if isinstance(entity, (Circle, Arc)):
            return ("circle", entity)
        raise Hk3dError(
            "la entidad '%s' no puede ser tangente (se esperaba línea, círculo o arco)"
            % (entity.id,)
        )

    def signed_distance(self, x, p1, p2, point):
        """Distancia signada de `point` a la recta `p1 -> p2` y su gradiente."""
        ax, ay = self.point_xy(x, p1)
        bx, by = self.point_xy(x, p2)
        px, py = self.point_xy(x, point)
        dx = bx - ax
        dy = by - ay
        wx = px - ax
        wy = py - ay
        cross = dx * wy - dy * wx
        length = math.hypot(dx, dy)
        row = {}
        if length < _EPS:
            self.accum_pair(row, p1, p2, wy, -wx)
            return cross, row
        value = cross / length
        gdx = wy / length - value * dx / (length * length)
        gdy = -wx / length - value * dy / (length * length)
        gwx = -dy / length
        gwy = dx / length
        self.accum_pair(row, p1, p2, gdx, gdy)
        self.accum(row, point, gwx, gwy)
        self.accum(row, p1, -gwx, -gwy)
        return value, row

    # ------------------------------------------------------------- armado ---

    def _build(self, spec, position):
        if not isinstance(spec, dict):
            raise Hk3dError("restricción inválida (se esperaba dict): %r" % (spec,))
        ctype = spec.get("type")
        if ctype not in _CLASSES:
            raise Hk3dError(
                "tipo de restricción desconocido: %r (soportados: %s)"
                % (ctype, ", ".join(CONSTRAINT_TYPES))
            )
        cid = spec.get("id")
        cid = "c%d" % (position + 1) if cid in (None, "") else str(cid)
        cls = _CLASSES[ctype]
        if ctype == "coincident":
            a, b = self._points_of(spec, cid, ctype, 2)
            return cls(cid, self, a, b)
        if ctype in ("horizontal", "vertical"):
            line = self._single_line(spec, cid, ctype)
            return cls(cid, self, line[0], line[1])
        if ctype in ("parallel", "perpendicular"):
            first, second = self._two_lines(spec, cid, ctype)
            return cls(cid, self, first, second)
        if ctype == "angle":
            first, second = self._two_lines(spec, cid, ctype)
            value = resolve_value(spec, self.values, self.parameters)
            return cls(cid, self, first, second, math.radians(value))
        if ctype == "distance":
            line = self._single_line(spec, cid, ctype)
            value = resolve_value(spec, self.values, self.parameters)
            return cls(cid, self, line[0], line[1], value)
        if ctype == "radius":
            entity = self._single_entity(spec, cid, ctype)
            value = resolve_value(spec, self.values, self.parameters)
            return cls(cid, self, self.resolve_measure(entity)[1], value)
        if ctype == "equal":
            entities = self._entity_list(spec)
            if len(entities) != 2:
                raise Hk3dError(
                    "la restricción '%s' (equal) necesita 'entities' con dos entidades"
                    % (cid,)
                )
            return cls(cid, self, entities[0], entities[1])
        if ctype == "tangent":
            first, second = self._tangent_operands(spec, cid)
            return cls(cid, self, first, second)
        if ctype == "symmetric":
            a, b, u, v = self._symmetric_args(spec, cid)
            return cls(cid, self, a, b, u, v)
        raise Hk3dError("tipo de restricción sin constructor: %r" % (ctype,))

    def _points_of(self, spec, cid, ctype, count):
        points = spec.get("points")
        if isinstance(points, (list, tuple)) and len(points) >= count:
            return [str(pid) for pid in points[:count]]
        single = spec.get("point")
        if count == 1 and single is not None:
            return [str(single)]
        raise Hk3dError(
            "la restricción '%s' (%s) necesita 'points' con %d ids de punto"
            % (cid, ctype, count)
        )

    def _single_entity(self, spec, cid, ctype):
        entities = self._entity_list(spec)
        if len(entities) != 1:
            raise Hk3dError(
                "la restricción '%s' (%s) necesita una entidad ('entity' o 'entities')"
                % (cid, ctype)
            )
        return entities[0]

    def _entity_list(self, spec):
        raw = spec.get("entities")
        if isinstance(raw, str):
            return [raw]
        if isinstance(raw, (list, tuple)):
            return [str(eid) for eid in raw]
        if spec.get("entity") is not None:
            return [str(spec["entity"])]
        return []

    def _as_line(self, eid, cid, ctype):
        entity = self.entity(eid)
        if not isinstance(entity, Line):
            raise Hk3dError(
                "la restricción '%s' (%s) necesita una línea; '%s' no lo es"
                % (cid, ctype, eid)
            )
        return (str(entity.p1), str(entity.p2))

    def _single_line(self, spec, cid, ctype):
        points = spec.get("points")
        if isinstance(points, (list, tuple)) and len(points) >= 2:
            return (str(points[0]), str(points[1]))
        entities = self._entity_list(spec)
        if len(entities) == 1:
            return self._as_line(entities[0], cid, ctype)
        raise Hk3dError(
            "la restricción '%s' (%s) necesita dos puntos ('points') o una línea ('entity')"
            % (cid, ctype)
        )

    def _two_lines(self, spec, cid, ctype):
        entities = self._entity_list(spec)
        if len(entities) == 2:
            return (
                self._as_line(entities[0], cid, ctype),
                self._as_line(entities[1], cid, ctype),
            )
        points = spec.get("points")
        if isinstance(points, (list, tuple)) and len(points) == 4:
            return (
                (str(points[0]), str(points[1])),
                (str(points[2]), str(points[3])),
            )
        raise Hk3dError(
            "la restricción '%s' (%s) necesita dos líneas ('entities') o cuatro puntos"
            % (cid, ctype)
        )

    def _tangent_operands(self, spec, cid):
        entities = self._entity_list(spec)
        points = spec.get("points")
        if len(entities) == 2:
            first = self._tangent_ref(entities[0], cid)
            second = self._tangent_ref(entities[1], cid)
            return first, second
        if (
            len(entities) == 1
            and isinstance(points, (list, tuple))
            and len(points) >= 2
        ):
            line = (str(points[0]), str(points[1]))
            return line, self._tangent_ref(entities[0], cid)
        raise Hk3dError(
            "la restricción '%s' (tangent) necesita dos entidades o una línea por "
            "'points' más una entidad curva" % (cid,)
        )

    def _tangent_ref(self, eid, cid):
        entity = self.entity(eid)
        if isinstance(entity, Line):
            return (str(entity.p1), str(entity.p2))
        if isinstance(entity, (Circle, Arc)):
            return entity
        raise Hk3dError(
            "la restricción '%s' (tangent) no admite la entidad '%s'" % (cid, eid)
        )

    def _symmetric_args(self, spec, cid):
        points = spec.get("points")
        if not isinstance(points, (list, tuple)) or len(points) < 2:
            raise Hk3dError(
                "la restricción '%s' (symmetric) necesita 'points' con dos puntos "
                "(y el eje en 'axis' o 'entities', o dos puntos más)"
                % (cid,)
            )
        if len(points) >= 4:
            return (str(points[0]), str(points[1]), str(points[2]), str(points[3]))
        axis = spec.get("axis")
        if axis is None:
            entities = self._entity_list(spec)
            if len(entities) == 1:
                axis = entities[0]
        if axis is None:
            raise Hk3dError(
                "la restricción '%s' (symmetric) necesita el eje ('axis' o 'entities')"
                % (cid,)
            )
        u, v = self._as_line(axis, cid, "symmetric")
        return (str(points[0]), str(points[1]), u, v)

    # ---------------------------------------------------------- evaluación --

    def pack(self):
        """Vector inicial `x` con la geometría actual del croquis."""
        x = [0.0] * self.n_vars
        for point in self.sketch.points:
            column = self._index.get(str(point.id))
            if column is not None:
                x[column] = float(point.x)
                x[column + 1] = float(point.y)
        for entity in self.sketch.entities:
            column = self._radius_index.get(str(entity.id))
            if column is not None:
                x[column] = float(entity.radius)
        return np.asarray(x, dtype=float)

    def unpack(self, x):
        """Devuelve `(points, radii)` resueltos: `{id: (x, y)}` y `{id: radio}`."""
        points = {}
        for point in self.sketch.points:
            pid = str(point.id)
            column = self._index.get(pid)
            if column is None:
                points[pid] = self._fixed[pid]
            else:
                points[pid] = (float(x[column]), float(x[column + 1]))
        radii = {}
        for entity in self.sketch.entities:
            column = self._radius_index.get(str(entity.id))
            if column is not None:
                radii[str(entity.id)] = float(x[column])
        return points, radii

    def dense_from_grads(self, grads):
        """Matriz densa `(len(grads), n_vars)` a partir de los gradientes por fila."""
        matrix = np.zeros((len(grads), self.n_vars), dtype=float)
        for index, row in enumerate(grads):
            for column, value in row.items():
                matrix[index, column] = value
        return matrix

    def residuals(self, x):
        """Vector de residuos del sistema completo."""
        x = np.asarray(x, dtype=float)
        parts = []
        for item in self.constraints:
            parts.extend(item._eval(x)[0])
        return np.asarray(parts, dtype=float)

    def jacobian(self, x):
        """Jacobiano analítico del sistema completo `(n_residuos, n_vars)`."""
        x = np.asarray(x, dtype=float)
        rows = []
        for item in self.constraints:
            rows.extend(item._eval(x)[1])
        return self.dense_from_grads(rows)

    def residual_norms(self, residuals):
        """Norma L2 del residuo de cada restricción (en el orden de `constraints`)."""
        norms = {}
        offset = 0
        for item in self.constraints:
            size = item.SIZE
            segment = residuals[offset:offset + size]
            offset += size
            norms[item.id] = float(np.linalg.norm(segment)) if segment.size else 0.0
        return norms

    def dof(self, x):
        """Grados de libertad: variables libres menos rango del Jacobiano en `x`."""
        if self.n_vars == 0:
            return 0
        jacobian = self.jacobian(x)
        if jacobian.size == 0:
            return self.n_vars
        singular = np.linalg.svd(jacobian, compute_uv=False)
        largest = float(singular[0]) if singular.size else 0.0
        tolerance = max(largest, 1.0) * 1e-9
        rank = int(np.count_nonzero(singular > tolerance))
        return self.n_vars - rank


# ------------------------------------------------------------- resultado ----


class SolveResult(object):
    """Resultado de resolver el croquis (no muta el croquis de entrada)."""

    def __init__(
        self,
        converged,
        residual_norm,
        dof,
        conflicts,
        points,
        radii,
        residuals=None,
        iterations=0,
        message="",
    ):
        self.converged = bool(converged)
        self.residual_norm = float(residual_norm)
        self.dof = int(dof)
        self.conflicts = list(conflicts)
        self.points = dict(points)
        self.radii = dict(radii)
        self.residuals = dict(residuals or {})
        self.iterations = int(iterations)
        self.message = str(message)

    def __repr__(self):
        return "SolveResult(converged=%r, residual_norm=%.3g, dof=%d, conflicts=%r)" % (
            self.converged,
            self.residual_norm,
            self.dof,
            self.conflicts,
        )


def solve(sketch, values=None, parameters=None, max_nfev=2000, tol=None):
    """Resuelve las restricciones del croquis y devuelve un `SolveResult`.

    No modifica `sketch`: la geometría resuelta vuelve en `result.points` y
    `result.radii`. Si el conjunto de restricciones es inconsistente,
    `converged` es `False`, `conflicts` trae los ids de las restricciones
    violadas y `points`/`radii` devuelven la geometría de entrada (nunca una
    geometría parcial).
    """
    limit = RESIDUAL_TOL if tol is None else float(tol)
    system = SketchSystem(sketch, values=values, parameters=parameters)
    x0 = system.pack()
    message = ""
    iterations = 0
    if system.n_vars == 0 or not system.constraints:
        x = x0
    else:
        outcome = least_squares(
            system.residuals,
            x0,
            jac=system.jacobian,
            method="trf",
            ftol=1e-14,
            xtol=1e-14,
            gtol=1e-14,
            max_nfev=int(max_nfev),
        )
        x = np.asarray(outcome.x, dtype=float)
        iterations = int(getattr(outcome, "nfev", 0))
        message = str(getattr(outcome, "message", ""))
    residuals = system.residuals(x)
    residual_norm = float(np.linalg.norm(residuals)) if residuals.size else 0.0
    per_constraint = system.residual_norms(residuals)
    converged = residual_norm <= limit
    conflicts = []
    if not converged:
        conflicts = [
            cid for cid in per_constraint if per_constraint[cid] > CONFLICT_TOL
        ]
    dof = system.dof(x)
    if converged:
        points, radii = system.unpack(x)
    else:
        points, radii = system.unpack(x0)
    return SolveResult(
        converged=converged,
        residual_norm=residual_norm,
        dof=dof,
        conflicts=conflicts,
        points=points,
        radii=radii,
        residuals=per_constraint,
        iterations=iterations,
        message=message,
    )
