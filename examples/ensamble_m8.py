# -*- coding: utf-8 -*-
"""Ejemplo M8 (S6): ensamble placa + pasador con joint y variante por tabla.

- Placa 40×40×20 mm con agujero pasante Ø10 mm (croquis 40×40 → extrude →
  cilindro por revolución Ø10 → `boolean` cut).
- Pasador Ø9.8 × 20 mm (croquis (r, z) → `revolve` 360).
- Joint de revoluta en el eje del agujero (Z por el centro de la placa).
- Tabla de configuraciones: fila base `pin_d = 9.8` y variante `pin_d = 10.4`.

Uso:
    source .venv/bin/activate
    python examples/ensamble_m8.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from examples.viga_parametrica import beam_sketch
from hk3d.assembly.component import Assembly, Placement
from hk3d.assembly.interference import check as check_interference
from hk3d.assembly.joint import Joint
from hk3d.assembly.solve import solve
from hk3d.core.config import ConfigTable
from hk3d.core.model import Document, Feature
from hk3d.core.topo_id import Ref
from hk3d.kernel.occ import OccBackend

LADO_PLACA = 40.0
ESPESOR_PLACA = 20.0
HOLE_D = 10.0
PIN_LEN = 20.0
PIN_BASE = 9.8
PIN_VARIANTE = 10.4
#: La placa se centra en el origen: el eje del agujero es el eje Z.
CENTRO = (0.0, 0.0, 0.0)


def _croquis(par: dict, ancho, alto, param_ancho, param_alto, dx=0.0, dy=0.0):
    """Croquis rectangular con dimensiones ligadas a parámetros del documento.

    `dx`, `dy` desplazan el croquis (para que el perfil de revolución tenga
    su r = 0 sobre el eje del agujero).
    """
    params = beam_sketch(ancho, alto)
    if dx or dy:
        for punto in params["points"]:
            punto["x"] = float(punto["x"]) + float(dx)
            punto["y"] = float(punto["y"]) + float(dy)
    params["B"] = param_ancho
    params["H"] = param_alto
    return params


def doc_placa():
    """Placa 40×40×20 con agujero pasante Ø10 centrado."""
    doc = Document(
        name="placa",
        parameters={"B": LADO_PLACA, "H": LADO_PLACA, "T": ESPESOR_PLACA, "hole_d": HOLE_D},
    )
    croquis = doc.add_feature(
        Feature(
            type="sketch",
            name="croquis",
            params=_croquis(
                {}, LADO_PLACA, LADO_PLACA, "B", "H",
                dx=-LADO_PLACA / 2.0, dy=-LADO_PLACA / 2.0,
            ),
        )
    )
    placa = doc.add_feature(
        Feature(
            type="extrude",
            name="placa",
            params={"depth": "T"},
            inputs=[Ref(croquis.id, "profile", "face")],
        )
    )
    croquis_agujero = doc.add_feature(
        Feature(
            type="sketch",
            name="croquis agujero",
            params=_croquis({}, HOLE_D / 2.0, ESPESOR_PLACA, "hole_d/2", "T"),
        )
    )
    agujero = doc.add_feature(
        Feature(
            type="revolve",
            name="agujero",
            params={"angle_deg": 360.0},
            inputs=[Ref(croquis_agujero.id, "profile", "face")],
        )
    )
    doc.add_feature(
        Feature(
            type="boolean",
            name="placa con agujero",
            params={"operation": {"kind": "cut"}},
            inputs=[Ref(placa.id, "body", "face"), Ref(agujero.id, "body", "face")],
        )
    )
    return doc


def doc_pasador(pin_d=PIN_BASE):
    """Pasador cilíndrico Ø `pin_d` × 20 mm (revolución exacta)."""
    doc = Document(name="pasador", parameters={"pin_d": float(pin_d), "H": PIN_LEN})
    croquis = doc.add_feature(
        Feature(
            type="sketch",
            name="croquis",
            params=_croquis({}, pin_d / 2.0, PIN_LEN, "pin_d/2", "H"),
        )
    )
    doc.add_feature(
        Feature(
            type="revolve",
            name="pasador",
            params={"angle_deg": 360.0},
            inputs=[Ref(croquis.id, "profile", "face")],
        )
    )
    return doc


def armar_ensamble(placa_doc, pasador_doc):
    """Ensamble: placa fija + pasador en el agujero, joint de revoluta en Z."""
    ensamble = Assembly("placa + pasador")
    ensamble.add_part("placa", placa_doc)
    ensamble.add_part("pasador", pasador_doc)
    placa = ensamble.add_component("placa", Placement(), name="placa")
    pasador = ensamble.add_component("pasador", Placement(), name="pasador")
    ensamble.ground = placa.id
    ensamble.add_joint(
        Joint(
            type="revolute",
            a=placa.id,
            b=pasador.id,
            axis_origin=(0.0, 0.0, 0.0),
            axis_direction=(0.0, 0.0, 1.0),
            value=0.0,
        )
    )
    return ensamble, placa, pasador


def main():
    kernel = OccBackend()
    placa_doc = doc_placa()
    tabla = ConfigTable(doc_pasador(), ["pin_d"], [[PIN_BASE], [PIN_VARIANTE]])
    configuraciones = tabla.configurations(kernel)

    resumen = []
    for configuracion in configuraciones:
        if configuracion.error:
            print("config pin_d=%s: ERROR %s" % (configuracion.values["pin_d"],
                                                 configuracion.error["message"]))
            continue
        ensamble, placa, pasador = armar_ensamble(placa_doc, configuracion.document)
        solved = solve(ensamble, kernel)
        interferencia = check_interference(ensamble, kernel)
        print(
            "config pin_d=%s: joint dof %d residual %.2e, interference: %.2f mm3"
            % (
                configuracion.values["pin_d"],
                solved["dof"],
                solved["residual"],
                interferencia["volume_mm3"],
            )
        )
        resumen.append((configuracion.values["pin_d"], interferencia["volume_mm3"]))

    base = dict(resumen).get(PIN_BASE, -1.0)
    variante = dict(resumen).get(PIN_VARIANTE, -1.0)
    ok = (
        abs(base - 0.0) <= 0.01
        and abs(variante - 128.18) <= 0.01
    )
    print("M8 VEREDICTO: %s" % ("OK" if ok else "FALLA"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
