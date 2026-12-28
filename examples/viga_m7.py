# -*- coding: utf-8 -*-
"""Ejemplo M7 (S5): "viga de 300 mm que aguante 2 kN" → features + FEA.

El traductor de este ejemplo es determinista y local (sin red): parsea el
largo y la carga del texto y emite el DSL de features paramétrico (croquis
restringido 25.4×25.4 + extrude). Después: `build_document` con el loop de
reparación, `recompute`, estudio FEA (M5) con verificación analítica.

Uso:
    source .venv/bin/activate
    python examples/viga_m7.py "viga de 300 mm que aguante 2 kN"
"""

import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from examples.viga_parametrica import beam_sketch
from hk3d.ai import repair
from hk3d.core.graph import recompute
from hk3d.core.topo_id import Ref
from hk3d.fea.study import Study
from hk3d.features.base import document_topo
from hk3d.kernel import shapes as _shapes
from hk3d.kernel.occ import OccBackend

#: Sección cuadrada por defecto del intérprete (mm).
SECCION_MM = 25.4


def traductor(texto, error=None):
    """Traductor determinista NL → DSL (sin red): largo y carga del texto."""
    largo = re.search(r"(\d+(?:\.\d+)?)\s*mm", texto)
    carga = re.search(r"(\d+(?:\.\d+)?)\s*kN", texto)
    if not largo or not carga:
        raise ValueError("el texto debe decir el largo en mm y la carga en kN")
    L = float(largo.group(1))
    return {
        "name": "viga %.0f mm (%.0f N)" % (L, float(carga.group(1)) * 1000.0),
        "parameters": {"L": L, "B": SECCION_MM, "H": SECCION_MM},
        "features": [
            {
                "name": "croquis",
                "type": "sketch",
                "params": beam_sketch(SECCION_MM, SECCION_MM),
            },
            {
                "name": "viga",
                "type": "extrude",
                "params": {"depth": "L"},
                "inputs": ["croquis"],
            },
        ],
    }


def _ref_cara(doc, fid, shape, centro):
    topo = document_topo(doc)
    for topo_id in topo.ids_of(shape, "face"):
        cara = topo.resolve(fid, topo_id)
        centro_cara = _shapes.face_centroid(cara)
        if max(abs(centro_cara[i] - centro[i]) for i in range(3)) < 1e-6:
            return Ref(fid, topo_id, "face")
    raise SystemExit("no se encontró la cara con centro %s" % (centro,))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    texto = " ".join(argv) if argv else "viga de 300 mm que aguante 2 kN"
    carga_n = float(re.search(r"(\d+(?:\.\d+)?)\s*kN", texto).group(1)) * 1000.0

    resultado = repair.build_document(texto, traductor, max_attempts=3)
    if not resultado.ok:
        print("no se pudo construir el documento: %s" % (resultado.final_error,))
        return 1
    doc = resultado.document
    kernel = OccBackend()
    reporte = recompute(doc, kernel)
    print("recompute ok (%d intentos, %d features)" % (resultado.attempts_count, len(reporte)))

    fid, shape = None, None
    for feature_id in reversed(list(reporte)):
        candidato = reporte[feature_id].shape
        if candidato is not None and not isinstance(candidato, (list, tuple, dict)):
            fid, shape = feature_id, candidato
            break
    if shape is None:
        print("el documento no produjo geometría")
        return 1
    volumen = float(kernel.volume(shape))
    print("volumen_mm3 %.1f" % volumen)

    bbox = _shapes.shape_bbox(shape)
    centro_apoyo = (bbox[0] + (bbox[3] - bbox[0]) / 2.0,
                    bbox[1] + (bbox[4] - bbox[1]) / 2.0,
                    bbox[2])
    centro_carga = (centro_apoyo[0], centro_apoyo[1], bbox[5])
    estudio = Study(
        doc=doc,
        kernel=kernel,
        feature_ids=[fid],
        loads=[{"type": "force", "ref": _ref_cara(doc, fid, shape, centro_carga),
                "value": carga_n, "dir": [0, -1, 0]}],
        supports=[{"ref": _ref_cara(doc, fid, shape, centro_apoyo), "dofs": [1, 2, 3]}],
        material="A36",
        mesh_size=5.0,
        idealization="beam",
        workdir=Path(tempfile.mkdtemp(prefix="hk3d-m7-")),
    )
    res = estudio.run()
    verificacion = res["verification"]
    print("u_max_mm %.3f (Navier %.3f)" % (res["u_max_mm"], verificacion["delta_navier_mm"]))
    print("mises_max_mpa %.1f (Navier %.1f)" % (res["mises_max_mpa"], verificacion["sigma_navier_mpa"]))
    print("sf %.2f" % res["sf"])
    print("verificacion_ok %s" % verificacion["ok"])

    ok = (
        verificacion["ok"]
        and res["sf"] >= 1.0
        and abs(res["u_max_mm"] - 2.59) <= 0.20 * 2.59
        and abs(res["mises_max_mpa"] - 219.7) <= 0.20 * 219.7
    )
    print("M7 VEREDICTO: %s" % ("OK" if ok else "FALLA"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
