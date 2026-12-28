# -*- coding: utf-8 -*-
"""Pipeline M1: geometría FreeCAD -> malla Gmsh -> solve CalculiX -> post.

La orquestación es 100% HK3D; los motores corren en procesos separados.
No dependemos de los nombres de sets que escribe Gmsh en el .inp: los
conjuntos de nodos y elementos del deck de CalculiX se escriben explícitos
con los ids que entrega la API de Gmsh.
"""

import subprocess
from pathlib import Path
from string import Template

import numpy as np

from . import paths
from .bridge_freecad import generar_viga
from .frd import resultados_maximos as _leer_frd

# Material de referencia (acero estructural, valores en MPa).
MATERIALES = {
    "A36": {"E": 200000.0, "nu": 0.3, "fy": 250.0},
}

# ---------------------------------------------------------------- S1+S2 ----

def mallar_y_escribir_deck(step_path, largo, carga_p, material="A36",
                           tamano_malla=5.0, out_inp="viga.inp"):
    """Malla el STEP con Gmsh CLI (subproceso, tet10) y escribe el .inp completo.

    - Cara x=0  -> NSET NFIJO (empotramiento)
    - Cara x=L  -> NSET NPUNTA (carga puntual distribuida entre nodos)
    - Todos los elementos -> EALL (sección sólida C3D10)

    La carga total `carga_p` (N, sentido -Y) se reparte uniformemente entre
    los nodos de la cara de punta. Devuelve (nodos_punta, out_inp_path).

    Desde M5 el mallado va por `hk3d/fea/mesher.py` (Gmsh CLI como proceso
    aparte): Gmsh es GPL-2.0+ y no se importa en este módulo.
    """
    from .fea import mesher  # import local: evita el ciclo fea -> pipeline

    out_inp = Path(out_inp)
    out_inp.parent.mkdir(parents=True, exist_ok=True)
    info = mesher.mesh(
        step_path,
        out_inp,
        tamano_malla=tamano_malla,
        planes={
            "NFIJO": ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
            "NPUNTA": ((float(largo), 0.0, 0.0), (1.0, 0.0, 0.0)),
        },
    )
    nodos_fijo = info.node_sets["NFIJO"]
    nodos_punta = info.node_sets["NPUNTA"]
    if not nodos_punta:
        raise RuntimeError("la cara de punta (x=%s) no tiene nodos en la malla" % largo)
    _adjuntar_deck(out_inp, None, nodos_fijo, nodos_punta, carga_p, material)
    return nodos_punta, out_inp


def _lineas_ids(ids, por_linea=16):
    """Ids en líneas de a `por_linea`, coma-separados (formato CalculiX)."""
    ids = [int(i) for i in ids]
    for i in range(0, len(ids), por_linea):
        yield ",".join(str(v) for v in ids[i:i + por_linea])


def _adjuntar_deck(inp_path, elementos, nodos_fijo, nodos_punta, carga_p, material):
    """Agrega el deck de CalculiX (material, BC, carga, step) al .inp.

    `elementos=None` significa que la malla ya declara `ELSET=EALL` (caso de
    `hk3d/fea/mesher.py`) y no hay que redefinirlo.
    """
    mat = MATERIALES[material]
    f_nodal = -float(carga_p) / len(nodos_punta)  # N, sentido -Y (dof 2)

    deck = ["** HK3D deck — caso estático lineal"]
    deck.append("*MATERIAL,NAME=%s" % material)
    deck.append("*ELASTIC")
    deck.append("%.1f,%.2f" % (mat["E"], mat["nu"]))
    if elementos is not None:
        deck.append("*ELSET,ELSET=EALL")
        deck.extend(_lineas_ids(elementos))
    deck.append("*SOLID SECTION,ELSET=EALL,MATERIAL=%s" % material)
    deck.append("*NSET,NSET=NFIJO")
    deck.extend(_lineas_ids(nodos_fijo))
    deck.append("*NSET,NSET=NPUNTA")
    deck.extend(_lineas_ids(nodos_punta))
    deck.append("*BOUNDARY")
    deck.append("NFIJO,1,3,0.0")
    deck.append("*STEP")
    deck.append("*STATIC")
    deck.append("*CLOAD")
    deck.extend("%d,2,%.6f" % (int(n), f_nodal) for n in nodos_punta)
    deck.append("*NODE FILE")
    deck.append("U")
    deck.append("*EL FILE")
    deck.append("S")
    deck.append("*END STEP")

    with open(inp_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(deck) + "\n")


# -------------------------------------------------------------------- S3 ----

def resolver(inp_path, timeout=600):
    """Corre CalculiX sobre el .inp; devuelve (job, frd_path, dat_path)."""
    inp_path = Path(inp_path)
    job = inp_path.stem
    proc = subprocess.run(
        [str(paths.CCX), job],
        cwd=str(inp_path.parent),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    frd = inp_path.with_suffix(".frd")
    dat = inp_path.with_suffix(".dat")
    if proc.returncode != 0 or not frd.exists():
        raise RuntimeError(
            "CalculiX falló (rc=%d). Salida:\n%s"
            % (proc.returncode, (proc.stdout + proc.stderr)[-2000:])
        )
    return job, frd, dat


def leer_resultados(frd_path):
    """Lee el .frd de CalculiX y devuelve dict con u_max y mises_max."""
    return _leer_frd(frd_path)


def run_m1(largo=254.0, ancho=25.4, alto=25.4, carga=1000.0,
           material="A36", tamano_malla=5.0, workdir=None):
    """Caso M1 completo: viga en voladizo con carga en la punta.

    Compara contra Navier: delta = P*L^3/(3*E*I), sigma = P*L*(h/2)/I.
    Devuelve dict con resultados FEM, analíticos y veredicto por tolerancia.
    """
    workdir = Path(workdir) if workdir else paths.WORKDIR
    workdir.mkdir(parents=True, exist_ok=True)
    estudio = workdir / ("viga_%dx%d" % (int(alto), int(largo)))
    estudio.mkdir(exist_ok=True)

    vol, step = generar_viga(largo, ancho, alto, estudio / "geometria.step")
    _, inp = mallar_y_escribir_deck(
        step, largo, carga, material, tamano_malla, estudio / "viga.inp"
    )
    job, frd, _ = resolver(inp)
    res = leer_resultados(frd)

    # Solución analítica (Navier).
    E = MATERIALES[material]["E"]
    fy = MATERIALES[material]["fy"]
    inercia = ancho * alto ** 3 / 12.0
    delta_navier = carga * largo ** 3 / (3.0 * E * inercia)
    sigma_navier = carga * largo * (alto / 2.0) / inercia

    tol = 0.20
    res.update({
        "volumen_mm3": vol,
        "delta_navier_mm": delta_navier,
        "sigma_navier_mpa": sigma_navier,
        "fy_mpa": fy,
        "sf_navier": fy / sigma_navier,
        "ok_u": abs(res["u_max_mm"] - delta_navier) <= tol * delta_navier,
        "ok_sigma": abs(res["mises_max_mpa"] - sigma_navier) <= tol * sigma_navier,
        "estudio": str(estudio),
    })
    return res
