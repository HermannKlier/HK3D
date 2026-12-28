# -*- coding: utf-8 -*-
"""Curvas y superficies NURBS de HK3D (M12): evaluación, nudos y área.

Matemática pura (sin OCP) para que el croquis, las features y los tests puedan
evaluar una NURBS sin cargar el kernel.

Convenciones:
- `control_points` de una curva: lista de puntos de igual dimensión (2D o 3D).
- `t` (curva) y `(u, v)` (superficie) viven en `[0, 1]`; fuera de rango se
  sujetan (clamp) al extremo.
- vector de nudos **clamped uniforme**: los `degree + 1` primeros valen 0, los
  `degree + 1` últimos valen 1 y los interiores son uniformes.
- evaluación racional por base de Cox–de Boor (De Boor sin recursión sobre los
  puntos de control: se combinan los `degree + 1` puntos activos con su peso).
"""

from .core.errors import Hk3dError

__all__ = [
    "nurbs_basis",
    "nurbs_eval",
    "nurbs_knots",
    "nurbs_surface_area",
    "nurbs_surface_eval",
    "nurbs_weights",
]


# ------------------------------------------------------------ validación ----


def _validar_grado(degree, nombre="grado"):
    if isinstance(degree, bool) or not isinstance(degree, int):
        raise Hk3dError("grado NURBS inválido: %r (se esperaba entero >= 1)" % (degree,))
    if degree < 1:
        raise Hk3dError("grado NURBS inválido: %r (debe ser >= 1)" % (degree,))
    return degree


def _validar_puntos(control_points, degree):
    try:
        puntos = [tuple(float(c) for c in p) for p in control_points]
    except (TypeError, ValueError):
        raise Hk3dError("puntos de control NURBS inválidos: %r" % (control_points,))
    if len(puntos) < degree + 1:
        raise Hk3dError(
            "una NURBS de grado %d necesita al menos %d puntos de control (recibió %d)"
            % (degree, degree + 1, len(puntos))
        )
    dimensiones = set(len(p) for p in puntos)
    if len(dimensiones) != 1:
        raise Hk3dError(
            "los puntos de control de la NURBS deben tener la misma dimensión"
        )
    return puntos


def _validar_pesos(cantidad, weights):
    if weights is None:
        return [1.0] * cantidad
    try:
        pesos = [float(w) for w in weights]
    except (TypeError, ValueError):
        raise Hk3dError("pesos NURBS inválidos: %r" % (weights,))
    if len(pesos) != cantidad:
        raise Hk3dError(
            "una NURBS con %d puntos de control necesita %d pesos (recibió %d)"
            % (cantidad, cantidad, len(pesos))
        )
    return pesos


def nurbs_weights(control_points, weights=None):
    """Pesos racionales validados: un float por punto de control (1.0 si faltan).

    Lanza `Hk3dError` si la cantidad de pesos no coincide con la de puntos de
    control o si algún peso no es numérico.
    """
    try:
        cantidad = len(control_points)
    except TypeError:
        raise Hk3dError("puntos de control NURBS inválidos: %r" % (control_points,))
    return _validar_pesos(cantidad, weights)


# --------------------------------------------------------------- nudos ------


def nurbs_knots(n_points, degree):
    """Vector de nudos clamped uniforme para `n_points` puntos de control."""
    degree = _validar_grado(degree, "grado")
    if n_points < degree + 1:
        raise Hk3dError(
            "una NURBS de grado %d necesita al menos %d puntos de control (recibió %d)"
            % (degree, degree + 1, n_points)
        )
    interiores = n_points - degree - 1
    knots = [0.0] * (degree + 1)
    for i in range(1, interiores + 1):
        knots.append(float(i) / (interiores + 1))
    knots += [1.0] * (degree + 1)
    return knots


def _span(knots, n, degree, t):
    """Índice del tramo `span` con `knots[span] <= t < knots[span + 1]`."""
    if t <= knots[degree]:
        return degree
    if t >= knots[n + 1]:
        return n
    low, high = degree, n + 1
    mid = (low + high) // 2
    while t < knots[mid] or t >= knots[mid + 1]:
        if t < knots[mid]:
            high = mid
        else:
            low = mid
        mid = (low + high) // 2
    return mid


def nurbs_basis(knots, degree, span, t):
    """Valores de las `degree + 1` funciones de base activas en el tramo `span`."""
    basis = [0.0] * (degree + 1)
    left = [0.0] * (degree + 1)
    right = [0.0] * (degree + 1)
    basis[0] = 1.0
    for j in range(1, degree + 1):
        left[j] = t - knots[span - j + 1]
        right[j] = knots[span + j] - t
        saved = 0.0
        for r in range(j):
            divisor = right[r + 1] + left[j - r]
            temp = 0.0 if divisor == 0.0 else basis[r] / divisor
            basis[r] = saved + right[r + 1] * temp
            saved = left[j - r] * temp
        basis[j] = saved
    return basis


# ---------------------------------------------------------------- curva -----


def nurbs_eval(control_points, degree, t, weights=None):
    """Punto de la curva NURBS en `t` (en `[0, 1]`, con clamp en los extremos)."""
    degree = _validar_grado(degree, "grado")
    puntos = _validar_puntos(control_points, degree)
    pesos = _validar_pesos(len(puntos), weights)
    knots = nurbs_knots(len(puntos), degree)
    n = len(puntos) - 1
    parametro = float(t)
    if parametro <= 0.0:
        parametro = 0.0
    elif parametro >= 1.0:
        parametro = 1.0
    span = _span(knots, n, degree, parametro)
    basis = nurbs_basis(knots, degree, span, parametro)
    acumulado = [0.0] * len(puntos[0])
    denominador = 0.0
    for i, valor in enumerate(basis):
        indice = span - degree + i
        peso = valor * pesos[indice]
        for eje in range(len(acumulado)):
            acumulado[eje] += peso * puntos[indice][eje]
        denominador += peso
    if denominador == 0.0:
        raise Hk3dError("NURBS degenerada: suma de pesos nula en t=%r" % (t,))
    return tuple(componente / denominador for componente in acumulado)


# ------------------------------------------------------------ superficie ----


def _validar_grilla(control_grid, degree_u, degree_v):
    degree_u = _validar_grado(degree_u, "grado_u")
    degree_v = _validar_grado(degree_v, "grado_v")
    filas = [list(fila) for fila in control_grid]
    if not filas or any(len(fila) != len(filas[0]) for fila in filas):
        raise Hk3dError("la grilla de control NURBS debe ser rectangular")
    if len(filas) < degree_u + 1:
        raise Hk3dError(
            "grado_u %d necesita al menos %d filas de puntos de control (recibió %d)"
            % (degree_u, degree_u + 1, len(filas))
        )
    if len(filas[0]) < degree_v + 1:
        raise Hk3dError(
            "grado_v %d necesita al menos %d columnas de puntos de control (recibió %d)"
            % (degree_v, degree_v + 1, len(filas[0]))
        )
    grilla = []
    for fila in filas:
        puntos = _validar_puntos(fila, degree_v)
        for punto in puntos:
            if len(punto) != len(puntos[0]):
                raise Hk3dError(
                    "los puntos de control de la grilla deben tener la misma dimensión"
                )
        grilla.append(puntos)
    dimension = len(grilla[0][0])
    if dimension != 3:
        raise Hk3dError(
            "una superficie NURBS necesita puntos de control [x, y, z] (recibió dimensión %d)"
            % (dimension,)
        )
    return grilla, degree_u, degree_v


def _validar_pesos_grilla(grilla, weights):
    filas = len(grilla)
    columnas = len(grilla[0])
    if weights is None:
        return [[1.0] * columnas for _ in range(filas)]
    pesos = [list(fila) for fila in weights]
    if len(pesos) != filas or any(len(fila) != columnas for fila in pesos):
        raise Hk3dError(
            "los pesos de la superficie deben ser una grilla %dx%d"
            % (filas, columnas)
        )
    return [[float(w) for w in fila] for fila in pesos]


def nurbs_surface_eval(control_grid, degree_u, degree_v, u, v, weights=None):
    """Punto de la superficie NURBS en `(u, v)` (ambos en `[0, 1]`)."""
    grilla, degree_u, degree_v = _validar_grilla(control_grid, degree_u, degree_v)
    pesos = _validar_pesos_grilla(grilla, weights)
    filas = len(grilla)
    columnas = len(grilla[0])
    knots_u = nurbs_knots(filas, degree_u)
    knots_v = nurbs_knots(columnas, degree_v)
    su = _sujetar(u)
    sv = _sujetar(v)
    span_u = _span(knots_u, filas - 1, degree_u, su)
    span_v = _span(knots_v, columnas - 1, degree_v, sv)
    base_u = nurbs_basis(knots_u, degree_u, span_u, su)
    base_v = nurbs_basis(knots_v, degree_v, span_v, sv)
    acumulado = [0.0, 0.0, 0.0]
    denominador = 0.0
    for i, valor_u in enumerate(base_u):
        fila = span_u - degree_u + i
        for j, valor_v in enumerate(base_v):
            columna = span_v - degree_v + j
            peso = valor_u * valor_v * pesos[fila][columna]
            punto = grilla[fila][columna]
            for eje in range(3):
                acumulado[eje] += peso * punto[eje]
            denominador += peso
    if denominador == 0.0:
        raise Hk3dError("superficie NURBS degenerada: suma de pesos nula en (%r, %r)" % (u, v))
    return tuple(componente / denominador for componente in acumulado)


def _sujetar(valor):
    parametro = float(valor)
    if parametro <= 0.0:
        return 0.0
    if parametro >= 1.0:
        return 1.0
    return parametro


def _derivadas(grilla, degree_u, degree_v, pesos, u, v, h=1.0e-6):
    """Derivadas parciales de la superficie por diferencias centrales."""
    u0, u1 = max(0.0, u - h), min(1.0, u + h)
    v0, v1 = max(0.0, v - h), min(1.0, v + h)
    pu0 = nurbs_surface_eval(grilla, degree_u, degree_v, u0, v, pesos)
    pu1 = nurbs_surface_eval(grilla, degree_u, degree_v, u1, v, pesos)
    pv0 = nurbs_surface_eval(grilla, degree_u, degree_v, u, v0, pesos)
    pv1 = nurbs_surface_eval(grilla, degree_u, degree_v, u, v1, pesos)
    du = tuple((pu1[eje] - pu0[eje]) / (u1 - u0) for eje in range(3))
    dv = tuple((pv1[eje] - pv0[eje]) / (v1 - v0) for eje in range(3))
    return du, dv


def _producto_cruz(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def nurbs_surface_area(control_grid, degree_u, degree_v, weights=None, orden=8):
    """Área de la superficie NURBS por cuadratura de Gauss–Legendre `orden`×`orden`."""
    grilla, degree_u, degree_v = _validar_grilla(control_grid, degree_u, degree_v)
    pesos = _validar_pesos_grilla(grilla, weights)
    try:
        import numpy
    except ImportError:  # pragma: no cover - numpy es dependencia del proyecto
        raise Hk3dError("nurbs_surface_area necesita numpy para la cuadratura")
    nodos, cargas = numpy.polynomial.legendre.leggauss(int(orden))
    total = 0.0
    for xi, wi in zip(nodos, cargas):
        u = 0.5 * (xi + 1.0)
        for eta, wj in zip(nodos, cargas):
            v = 0.5 * (eta + 1.0)
            du, dv = _derivadas(grilla, degree_u, degree_v, pesos, u, v)
            normal = _producto_cruz(du, dv)
            norma = (normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2) ** 0.5
            total += wi * wj * norma
    return 0.25 * total
