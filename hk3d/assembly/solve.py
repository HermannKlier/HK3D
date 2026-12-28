# -*- coding: utf-8 -*-
"""Solve de ensambles (S2 de M8): placements globales desde el componente fijo.

`solve(assembly)` recorre los joints desde el componente de tierra (ground) y
compone los placements: cada joint aplica su transformación (giro para la
revoluta, deslizamiento para la prismática, ambos para la cilíndrica) sobre
el placement del componente fijo.

Devuelve `{placements, dof, free_dof, unresolved, joints, residual}`. Un
ciclo de joints es inconsistente y lanza `AssemblyError` nombrando los
componentes del ciclo.
"""

import math

import numpy as np

from .component import AssemblyError, Placement
from .joint import DOF, FREE_DOF, Joint


def _rotacion_sobre_eje(direccion, angulo_deg):
    """Matriz 4×4 de rotación `angulo_deg` alrededor de la dirección (por el origen)."""
    x, y, z = (float(v) for v in direccion)
    norma = math.sqrt(x * x + y * y + z * z)
    if norma == 0.0:
        raise AssemblyError("eje de joint nulo")
    x, y, z = x / norma, y / norma, z / norma
    angulo = math.radians(float(angulo_deg))
    c, s = math.cos(angulo), math.sin(angulo)
    c1 = 1.0 - c
    matriz = np.eye(4)
    matriz[:3, :3] = [
        [c + x * x * c1, x * y * c1 - z * s, x * z * c1 + y * s],
        [y * x * c1 + z * s, c + y * y * c1, y * z * c1 - x * s],
        [z * x * c1 - y * s, z * y * c1 + x * s, c + z * z * c1],
    ]
    return matriz


def _traslacion_sobre_eje(direccion, distancia):
    x, y, z = (float(v) for v in direccion)
    norma = math.sqrt(x * x + y * y + z * z)
    if norma == 0.0:
        raise AssemblyError("eje de joint nulo")
    matriz = np.eye(4)
    matriz[:3, 3] = [
        x / norma * float(distancia),
        y / norma * float(distancia),
        z / norma * float(distancia),
    ]
    return matriz


def _matriz_a_placement(matriz):
    from .component import _euler_xyz

    return Placement(
        tuple(float(v) for v in matriz[:3, 3]),
        _euler_xyz(matriz[:3, :3]),
    )


def _recorrido_con_ciclo(assembly):
    """Detecta ciclos en el grafo de joints (no dirigido, sin contar padres)."""
    adyacencia = {}
    for joint in assembly.joints:
        adyacencia.setdefault(joint.a, []).append((joint.b, joint))
        adyacencia.setdefault(joint.b, []).append((joint.a, joint))

    estado = {}  # componente -> 1 visitando, 2 terminado
    pila = []

    def visitar(nodo, joint_padre=None):
        estado[nodo] = 1
        pila.append(nodo)
        for vecino, joint in adyacencia.get(nodo, []):
            if joint.id == joint_padre:
                continue
            if estado.get(vecino) == 1:
                inicio = pila.index(vecino)
                raise AssemblyError(
                    "ciclo de joints inconsistente entre los componentes: %s"
                    % " -> ".join(pila[inicio:] + [vecino])
                )
            if estado.get(vecino) is None:
                visitar(vecino, joint.id)
        pila.pop()
        estado[nodo] = 2

    for componente in list(assembly.components):
        if estado.get(componente) is None:
            visitar(componente)
    return adyacencia


def _delta_del_joint(joint, origen, direccion):
    """Transformación local del joint (4×4) en el sistema del componente fijo."""
    matriz = np.eye(4)
    if joint.type in ("revolute", "cylindrical"):
        matriz = _rotacion_sobre_eje(direccion, joint.value).dot(matriz)
    if joint.type in ("prismatic", "cylindrical"):
        distancia = joint.sliding if joint.type == "cylindrical" else joint.value
        matriz = _traslacion_sobre_eje(direccion, distancia).dot(matriz)
    # Mover el eje por `origen`: T(origen) · M · T(-origen)
    traslado = np.eye(4)
    traslado[:3, 3] = [float(v) for v in origen]
    inverso = np.eye(4)
    inverso[:3, 3] = [-float(v) for v in origen]
    return traslado.dot(matriz).dot(inverso)


def solve(assembly, kernel=None):
    """Resuelve los placements globales del ensamble desde el componente fijo."""
    if not assembly.components:
        raise AssemblyError("el ensamble no tiene componentes")
    adyacencia = _recorrido_con_ciclo(assembly)

    tierra = assembly.ground or next(iter(assembly.components))
    if tierra not in assembly.components:
        raise AssemblyError("componente de tierra inexistente: %r" % (tierra,))

    placements = {tierra: assembly.components[tierra].placement}
    ejes = {}
    pendientes = [(tierra, None)]
    orden = [tierra]
    while pendientes:
        actual, _ = pendientes.pop(0)
        for vecino, joint in adyacencia.get(actual, []):
            if vecino in placements:
                continue
            if joint.a == actual:
                fijo, movil = joint.a, joint.b
            else:
                fijo, movil = joint.b, joint.a
            origen, direccion = joint.eje(assembly, kernel)
            ejes[joint.id] = (origen, direccion)
            delta = _delta_del_joint(joint, origen, direccion)
            matriz = placements[actual].matriz().dot(delta)
            placements[movil] = _matriz_a_placement(matriz)
            orden.append(movil)
            pendientes.append((movil, None))

    # Residual: diferencia entre el placement resuelto y la composición exacta.
    residual = 0.0
    for joint in assembly.joints:
        if joint.a in placements and joint.b in placements and joint.id in ejes:
            origen, direccion = ejes[joint.id]
            delta = _delta_del_joint(joint, origen, direccion)
            esperado = placements[joint.a].matriz().dot(delta)
            obtenido = placements[joint.b].matriz()
            residual = max(residual, float(np.abs(esperado - obtenido).max()))

    dof = sum(DOF[joint.type] for joint in assembly.joints)
    free_dof = sum(FREE_DOF[joint.type] for joint in assembly.joints)
    no_resueltos = [c for c in assembly.components if c not in placements]
    return {
        "ground": tierra,
        "placements": placements,
        "dof": dof,
        "free_dof": free_dof,
        "unresolved": no_resueltos,
        "joints": {
            joint.id: {"axis_origin": ejes.get(joint.id, (None, None))[0],
                       "axis_direction": ejes.get(joint.id, (None, None))[1],
                       "dof": DOF[joint.type]}
            for joint in assembly.joints
        },
        "residual": residual,
    }
