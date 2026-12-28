# -*- coding: utf-8 -*-
"""Mallado por subproceso Gmsh CLI (S1 de M5).

Regla de licencia (docs/CONVENCIONES.md §2): Gmsh es GPL-2.0+, así que HK3D
lo invoca como PROCESO APARTE (`paths.GMSH_BIN`) y nunca lo importa. Este
módulo genera el script `.geo`, corre `gmsh -3 -format msh2`, lee la malla
con meshio y escribe el `.inp` de CalculiX (C3D10) con los NSET pedidos.

A diferencia de Gmsh, que al escribir `.inp` convierte los grupos físicos 2D
en elementos de tensión plana (que CalculiX rechaza, ver Log L4 de M1), acá
los elementos salen solo del bloque de tetraedros y los NSET se arman por
geometría (plano) o los aporta el llamador.
"""

import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import meshio
import numpy as np

from .. import paths

#: meshio normaliza el orden de nodos de tetra10 a VTK, que es el mismo que
#: Abaqus/CalculiX C3D10 (4=arista 0-1, 5=1-2, 6=2-0, 7=0-3, 8=1-3, 9=2-3),
#: así que no hay que reordenar nada (Gmsh crudo tiene 8 y 9 al revés).
_ABAQUS_ORDER = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9)

#: Tolerancia geométrica para considerar un nodo sobre un plano (mm).
PLANE_TOL = 1e-6


class MesherError(Exception):
    """Falla el mallado: binario ausente, código ≠ 0 o malla sin tetraedros."""


@dataclass
class MeshInfo:
    """Resultado de `mesh()`."""

    inp: Path
    msh: Path
    nodes: int
    elements: int
    element_type: str
    node_sets: dict = field(default_factory=dict)
    sizes: dict = field(default_factory=dict)
    wall_time_s: float = 0.0


def _geo_script(step_path, tamano_malla, tamano_local=None):
    """Script `.geo`: STEP por OpenCASCADE, tetraedros de 2.º orden, refinamiento local."""
    lineas = [
        'SetFactory("OpenCASCADE");',
        'Merge "%s";' % Path(step_path).resolve(),
        "Mesh.MeshSizeMax = %.6f;" % float(tamano_malla),
        "Mesh.MeshSizeMin = %.6f;" % (float(tamano_malla) / 20.0),
        "Mesh.ElementOrder = 2;",
    ]
    if tamano_local:
        campos = []
        for indice, espec in enumerate(tamano_local, start=1):
            x, y, z, radio, tamano = espec
            lineas.extend(
                [
                    "Field[%d] = Ball;" % indice,
                    "Field[%d].XCenter = %r;" % (indice, float(x)),
                    "Field[%d].YCenter = %r;" % (indice, float(y)),
                    "Field[%d].ZCenter = %r;" % (indice, float(z)),
                    "Field[%d].Radius = %r;" % (indice, float(radio)),
                    "Field[%d].VIn = %r;" % (indice, float(tamano)),
                    "Field[%d].VOut = %r;" % (indice, float(tamano_malla)),
                ]
            )
            campos.append(indice)
        linea_min = len(campos) + 1
        lineas.extend(
            [
                "Field[%d] = Min;" % linea_min,
                "Field[%d].FieldsList = {%s};" % (linea_min, _join_fields(campos)),
                "Background Field = %d;" % linea_min,
            ]
        )
    return "\n".join(lineas) + "\n"


def _join_fields(campos):
    return ",".join(str(c) for c in campos)


def _run_gmsh(geo_text, geo_path, msh_path, timeout):
    geo_path.parent.mkdir(parents=True, exist_ok=True)
    geo_path.write_text(geo_text, encoding="utf-8")
    orden = [str(paths.GMSH_BIN), str(geo_path), "-3", "-format", "msh2", "-o", str(msh_path)]
    try:
        proc = subprocess.run(orden, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise MesherError("no se encontró el binario de Gmsh (%s): %s" % (paths.GMSH_BIN, exc))
    except subprocess.TimeoutExpired:
        raise MesherError("Gmsh excedió el timeout de %s s" % (timeout,))
    salida = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0 or not msh_path.exists():
        raise MesherError(
            "Gmsh falló (código de salida %d):\n%s" % (proc.returncode, salida[-2000:])
        )
    return salida


def _nodos_en_plano(points, punto, normal, tol=PLANE_TOL):
    """Ids (1-based) de los nodos sobre el plano `punto` + `normal`."""
    puntos = np.asarray(points, dtype=float)
    normal = np.asarray(normal, dtype=float)
    norma = np.linalg.norm(normal)
    if norma == 0.0:
        raise MesherError("normal de plano nula")
    normal = normal / norma
    distancias = np.abs((puntos - np.asarray(punto, dtype=float)) @ normal)
    return [int(i) + 1 for i in np.nonzero(distancias <= tol)[0]]


def _lineas_ids(ids, por_linea=16):
    ids = [int(i) for i in ids]
    for i in range(0, len(ids), por_linea):
        yield ",".join(str(v) for v in ids[i:i + por_linea])


def write_inp(inp_path, points, tets, element_type="C3D10", node_sets=None, extra_nodes=None):
    """Escribe nodos, elementos y NSET de un `.inp` (sin deck de material)."""
    inp_path = Path(inp_path)
    with open(inp_path, "w", encoding="utf-8") as fh:
        fh.write("*NODE\n")
        fh.write("** HK3D — malla generada por Gmsh CLI (subproceso)\n")
        for i, p in enumerate(points, start=1):
            fh.write("%d,%.9g,%.9g,%.9g\n" % (i, float(p[0]), float(p[1]), float(p[2])))
        fh.write("*ELEMENT,TYPE=%s,ELSET=EALL\n" % element_type)
        for i, elem in enumerate(tets, start=1):
            fh.write("%d,%s\n" % (i, ",".join(str(int(n) + 1) for n in elem)))
        for nombre, ids in (node_sets or {}).items():
            fh.write("*NSET,NSET=%s\n" % nombre)
            for linea in _lineas_ids(ids):
                fh.write(linea + "\n")
    return inp_path


def mesh(step_path, out_inp, tamano_malla=5.0, tamano_local=None, planes=None, timeout=300):
    """Malla `step_path` con Gmsh CLI y escribe `out_inp` (C3D10 + NSET).

    - `tamano_malla`: tamaño global (mm).
    - `tamano_local`: lista de `(x, y, z, radio, tamano)` — esferas de
      refinamiento (campos `Ball` de Gmsh).
    - `planes`: `{nombre: (punto, normal)}` → arma un `*NSET` con los nodos
      sobre cada plano. Si es `None`, usa apoyo en x=0 y carga en x=max.
    Devuelve `MeshInfo`.
    """
    step_path = Path(step_path)
    out_inp = Path(out_inp)
    out_inp.parent.mkdir(parents=True, exist_ok=True)
    if not step_path.exists():
        raise MesherError("no existe el STEP: %s" % step_path)
    msh_path = out_inp.with_suffix(".msh")
    geo_path = out_inp.with_suffix(".geo")

    inicio = time.perf_counter()
    _run_gmsh(_geo_script(step_path, tamano_malla, tamano_local), geo_path, msh_path, timeout)
    malla = meshio.read(str(msh_path))
    points = np.asarray(malla.points, dtype=float)

    tets = None
    element_type = None
    for celda in malla.cells:
        if celda.type == "tetra10":
            tets = np.asarray(celda.data)[:, list(_ABAQUS_ORDER)]
            element_type = "C3D10"
            break
        if celda.type == "tetra" and tets is None:
            tets = np.asarray(celda.data)
            element_type = "C3D4"
    if tets is None or len(tets) == 0:
        raise MesherError("Gmsh no generó tetraedros en %s" % msh_path)

    if planes is None:
        xmax = float(points[:, 0].max())
        planes = {"SUPPORT": ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
                  "LOAD": ((xmax, 0.0, 0.0), (1.0, 0.0, 0.0))}
    node_sets = {}
    for nombre, (punto, normal) in (planes or {}).items():
        node_sets[nombre] = _nodos_en_plano(points, punto, normal)

    write_inp(out_inp, points, tets, element_type=element_type, node_sets=node_sets)
    return MeshInfo(
        inp=out_inp,
        msh=msh_path,
        nodes=int(points.shape[0]),
        elements=int(len(tets)),
        element_type=element_type,
        node_sets=node_sets,
        sizes={"global": float(tamano_malla)},
        wall_time_s=time.perf_counter() - inicio,
    )
