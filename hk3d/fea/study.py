# -*- coding: utf-8 -*-
"""`Study`: FEA por intención (S2, S6 de M5).

Contrato de `docs/EJECUCION.md`: `id`, `name`, `feature_ids`, `loads`,
`supports`, `material`, `mesh_size`, `result`, `run()`. Las caras de carga y
apoyo se referencian con `Ref` y se resuelven con `TopoId.resolve` ANTES de
mallar. `run()` devuelve `{u_max_mm, mises_max_mpa, sf, verification, ...}`.

El sólido se malla con Gmsh CLI (subproceso) y se resuelve con `ccx`
(subproceso); cuando la pieza es esbelta (razón ≤ 0.2) se idealiza como viga
B31 (S7) salvo que el estudio pida `idealization="solid"`.
"""

import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import pipeline
from ..core.graph import recompute
from ..features.base import document_topo
from ..kernel import shapes as _shapes
from . import intent, mesher, solver, verify

#: Número de elementos de viga de la idealización 1D.
BEAM_ELEMENTS = 20

#: Tamaño global por defecto (el de M1).
DEFAULT_MESH_SIZE = 5.0


class UnknownMaterial(Exception):
    """Material fuera de `hk3d/pipeline.py::MATERIALES`."""


def _lineas_ids(ids, por_linea=16):
    ids = [int(i) for i in ids]
    for i in range(0, len(ids), por_linea):
        yield ",".join(str(v) for v in ids[i:i + por_linea])


def _eje_mayor(vector):
    vector = np.asarray(vector, dtype=float)
    return int(np.argmax(np.abs(vector)))


def _dimensiones(shape):
    xmin, ymin, zmin, xmax, ymax, zmax = _shapes.shape_bbox(shape)
    return np.array([xmax - xmin, ymax - ymin, zmax - zmin], dtype=float)


@dataclass
class Study:
    """Estudio estático lineal de una pieza con cargas y apoyos por `Ref`."""

    id: str = ""
    name: str = "estudio"
    doc: object = None
    kernel: object = None
    feature_ids: list = field(default_factory=list)
    loads: list = field(default_factory=list)
    supports: list = field(default_factory=list)
    material: str = "A36"
    mesh_size: object = None
    result: object = None
    idealization: str = "auto"        # "auto" | "solid" | "beam"
    mesh_independence: bool = False
    workdir: object = None

    # ------------------------------------------------------------ helpers ---

    def _shape(self):
        if self.doc is None or self.kernel is None:
            raise ValueError("Study necesita doc y kernel")
        report = recompute(self.doc, self.kernel)
        ids = list(self.feature_ids) if self.feature_ids else list(self.doc.features)
        for fid in reversed(list(report)) :
            if ids and fid not in ids:
                continue
            shape = report[fid].shape
            if shape is not None and not isinstance(shape, (list, tuple, dict)):
                return shape
        raise ValueError("el estudio no encontró ninguna geometría en %s" % (ids,))

    def _resolver_ref(self, ref):
        topo = document_topo(self.doc)
        return topo.resolve(ref.feature_id, ref.topo_id)

    def _planos(self):
        planos = {}
        for indice, apoyo in enumerate(self.supports):
            cara = self._resolver_ref(apoyo["ref"])
            planos["SUPPORT%d" % indice if indice else "SUPPORT"] = (
                _shapes.face_centroid(cara),
                _shapes.face_normal(cara),
            )
        for indice, carga in enumerate(self.loads):
            cara = self._resolver_ref(carga["ref"])
            planos["LOAD%d" % indice if indice else "LOAD"] = (
                _shapes.face_centroid(cara),
                _shapes.face_normal(cara),
            )
        return planos

    def _datos_carga(self):
        carga = self.loads[0]
        direccion = np.asarray(carga.get("dir", [0.0, -1.0, 0.0]), dtype=float)
        eje = _eje_mayor(direccion)
        fuerza = float(carga["value"]) * float(direccion[eje])
        return {"value": float(carga["value"]), "axis": eje, "dof": eje + 1, "force": fuerza}

    # ------------------------------------------------------------ corrida ---

    def run(self):
        """Corre el estudio y devuelve `{u_max_mm, mises_max_mpa, sf, verification, ...}`."""
        if self.material not in pipeline.MATERIALES:
            raise UnknownMaterial(
                "material desconocido %r (disponibles: %s)"
                % (self.material, ", ".join(sorted(pipeline.MATERIALES)))
            )
        material = pipeline.MATERIALES[self.material]
        h = float(self.mesh_size if self.mesh_size is not None else DEFAULT_MESH_SIZE)
        inicio = time.perf_counter()

        shape = self._shape()
        planos = self._planos()  # resuelve las Ref ANTES de mallar (BrokenReference propaga)
        datos = self._datos_carga()

        dims = _dimensiones(shape)
        largo = float(dims.max())
        eje_viga = int(np.argmax(dims))
        alto = float(dims[datos["axis"]])
        # ancho = dimensión transversal perpendicular al eje de la viga y a la carga
        restantes = [i for i in range(3) if i not in (datos["axis"], eje_viga)]
        ancho = float(dims[restantes[0]]) if restantes else alto
        eje_ancho = restantes[0] if restantes else (eje_viga + 1) % 3

        if self.idealization == "auto":
            ideal = intent.idealize(shape)
            tipo = ideal["idealization"]
        else:
            ideal = {"idealization": self.idealization, "ratio": None, "dims": list(dims)}
            tipo = self.idealization
            if tipo not in ("solid", "beam"):
                tipo = "solid"

        directorio = Path(self.workdir) if self.workdir else Path(tempfile.mkdtemp(prefix="hk3d-fea-"))
        directorio.mkdir(parents=True, exist_ok=True)
        inp = directorio / "estudio.inp"

        if tipo == "beam":
            res = self._correr_viga(inp, planos, datos, shape, ancho, alto, eje_viga, eje_ancho)
        else:
            res = self._correr_solido(inp, shape, planos, datos, h)

        res["idealization"] = tipo
        res["idealization_ratio"] = ideal.get("ratio")
        res["mesh_size"] = h if tipo == "solid" else None
        res["material"] = self.material
        res["wall_time_s"] = time.perf_counter() - inicio

        verificacion = verify.verify(
            res,
            largo=largo,
            ancho=ancho,
            alto=alto,
            carga=datos["value"],
            E=material["E"],
            fy=material["fy"],
        )
        verificacion["idealization"] = tipo
        verificacion["idealization_ratio"] = ideal.get("ratio")

        if self.mesh_independence and tipo == "solid":
            verificacion["mesh_independence"] = self._independencia(
                directorio, shape, planos, datos, h, res
            )

        res["verification"] = verificacion
        self.result = res
        return res

    # ------------------------------------------------------------- sólido ---

    def _correr_solido(self, inp, shape, planos, datos, h):
        directorio = inp.parent
        step = directorio / "modelo.step"
        self.kernel.export_step(shape, str(step))
        esferas = intent.local_sizes(shape, h)
        info = mesher.mesh(
            step,
            inp,
            tamano_malla=h,
            tamano_local=esferas or None,
            planes={k: (v[0], v[1]) for k, v in planos.items()},
        )
        _agregar_deck_solido(inp, self.material, info.node_sets, datos)
        res = solver.solve(inp, material=self.material)
        res["nodes"] = info.nodes
        res["elements"] = info.elements
        res["element_type"] = info.element_type
        return res

    def _independencia(self, directorio, shape, planos, datos, h, nominal):
        h2 = h / 2.0
        inp2 = directorio / ("estudio_h_%s.inp" % ("%g" % h2).replace(".", "p"))
        step = directorio / "modelo.step"
        if not step.exists():
            self.kernel.export_step(shape, str(step))
        esferas = intent.local_sizes(shape, h2)
        info = mesher.mesh(
            step,
            inp2,
            tamano_malla=h2,
            tamano_local=esferas or None,
            planes={k: (v[0], v[1]) for k, v in planos.items()},
        )
        _agregar_deck_solido(inp2, self.material, info.node_sets, datos)
        fino = solver.solve(inp2, material=self.material)

        delta_u = abs(fino["u_max_mm"] - nominal["u_max_mm"]) / max(nominal["u_max_mm"], 1e-12) * 100.0
        # El pico de von Mises en el empotramiento es una singularidad que crece
        # con el refinamiento; la independencia se mide sobre el percentil 99.9.
        pico_nominal = nominal.get("mises_p999_mpa") or nominal["mises_max_mpa"]
        pico_fino = fino.get("mises_p999_mpa") or fino["mises_max_mpa"]
        delta_s = abs(pico_fino - pico_nominal) / max(pico_nominal, 1e-12) * 100.0
        delta_pico = (
            abs(fino["mises_max_mpa"] - nominal["mises_max_mpa"])
            / max(nominal["mises_max_mpa"], 1e-12)
            * 100.0
        )
        return {
            "sizes": [h, h2],
            "delta_u_pct": delta_u,
            "delta_mises_pct": delta_s,
            "converged": bool(delta_u <= 10.0 and delta_s <= 10.0),
            "mises_metric": "p99.9 nodal",
            "delta_mises_peak_pct": delta_pico,
            "mises_p999_nominal_mpa": pico_nominal,
            "mises_p999_fine_mpa": pico_fino,
            "u_fine_mm": fino["u_max_mm"],
            "mises_fine_mpa": fino["mises_max_mpa"],
            "nodes_fine": info.nodes,
        }

    # --------------------------------------------------------------- viga ---

    def _correr_viga(self, inp, planos, datos, shape, ancho, alto, eje_viga, eje_ancho):
        apoyo, normal = list(planos.values())[0]
        carga_punto, _ = list(planos.values())[1] if len(planos) > 1 else (apoyo, normal)
        inicio = np.asarray(apoyo, dtype=float)
        fin = np.asarray(carga_punto, dtype=float)
        t1 = float(ancho)
        t2 = float(alto)
        # dirección local 1 de la viga: perpendicular al eje (el "ancho")
        n1 = np.zeros(3)
        n1[int(eje_ancho)] = 1.0
        _escribir_viga(inp, inicio, fin, BEAM_ELEMENTS, self.material, t1, t2, n1, datos)
        res = solver.solve(inp, material=self.material)
        res["nodes"] = BEAM_ELEMENTS + 1
        res["elements"] = BEAM_ELEMENTS
        res["element_type"] = "B31"
        return res


# --------------------------------------------------------------- deck ------

def _agregar_deck_solido(inp_path, material, node_sets, datos):
    """Agrega material, sección sólida, apoyo, paso estático y carga al .inp."""
    mat = pipeline.MATERIALES[material]
    nombres = sorted(node_sets)
    apoyo = nombres[0] if nombres else "SUPPORT"
    cargando = [n for n in nombres if n != apoyo] or nombres
    nodos_carga = []
    for nombre in cargando:
        nodos_carga.extend(node_sets[nombre])
    nodos_carga = sorted(set(nodos_carga))
    if not nodos_carga:
        raise mesher.MesherError("la cara de carga no tiene nodos en la malla")
    f_nodal = datos["force"] / len(nodos_carga)
    with open(inp_path, "a", encoding="utf-8") as fh:
        fh.write("** HK3D deck — estático lineal (capa de intención)\n")
        fh.write("*MATERIAL,NAME=%s\n*ELASTIC\n%.1f,%.2f\n" % (material, mat["E"], mat["nu"]))
        fh.write("*SOLID SECTION,ELSET=EALL,MATERIAL=%s\n" % material)
        fh.write("*BOUNDARY\n")
        fh.write("%s,1,3,0.0\n" % apoyo)
        fh.write("*STEP\n*STATIC\n*CLOAD\n")
        for nodo in nodos_carga:
            fh.write("%d,%d,%.6f\n" % (int(nodo), int(datos["dof"]), f_nodal))
        fh.write("*NODE FILE\nU\n*EL FILE\nS\n*END STEP\n")


def _escribir_viga(inp_path, inicio, fin, n_elem, material, t1, t2, n1, datos):
    """Escribe un modelo 1D de viga (B31) entre dos puntos."""
    mat = pipeline.MATERIALES[material]
    inicio = np.asarray(inicio, dtype=float)
    fin = np.asarray(fin, dtype=float)
    with open(inp_path, "w", encoding="utf-8") as fh:
        fh.write("*NODE\n")
        for i in range(n_elem + 1):
            punto = inicio + (fin - inicio) * (float(i) / n_elem)
            fh.write("%d,%.9g,%.9g,%.9g\n" % (i + 1, punto[0], punto[1], punto[2]))
        fh.write("*ELEMENT,TYPE=B31,ELSET=EALL\n")
        for i in range(n_elem):
            fh.write("%d,%d,%d\n" % (i + 1, i + 1, i + 2))
        fh.write("*NSET,NSET=NFIJO\n1\n")
        fh.write("*MATERIAL,NAME=%s\n*ELASTIC\n%.1f,%.2f\n" % (material, mat["E"], mat["nu"]))
        fh.write("*BEAM SECTION,ELSET=EALL,MATERIAL=%s,SECTION=RECT\n" % material)
        fh.write("%.6f,%.6f\n" % (t1, t2))
        fh.write("%.6f,%.6f,%.6f\n" % (n1[0], n1[1], n1[2]))
        fh.write("*BOUNDARY\nNFIJO,1,6,0.0\n")
        fh.write("*STEP\n*STATIC\n*CLOAD\n")
        fh.write("%d,%d,%.6f\n" % (n_elem + 1, int(datos["dof"]), float(datos["force"])))
        fh.write("*NODE FILE\nU\n*EL FILE\nS\n*END STEP\n")
