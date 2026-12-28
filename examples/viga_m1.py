# -*- coding: utf-8 -*-
"""Caso M1: viga en voladizo 254x25.4x25.4 mm, carga de 1000 N en la punta.

Ejecutar desde HK3D con el venv activo:
    source .venv/bin/activate
    python examples/viga_m1.py

Verificación (Spec S3): el FEM debe reproducir Navier dentro de ±20%.
    delta_navier = P*L^3/(3*E*I) ~ 0.787 mm
    sigma_navier = P*L*(h/2)/I   ~ 9.30 MPa  (SF vs A36 ~ 25)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hk3d.pipeline import run_m1


def main():
    res = run_m1()

    print("=" * 62)
    print("HK3D M1 — viga en voladizo (FreeCAD -> Gmsh -> CalculiX)")
    print("=" * 62)
    print("Estudio          : %s" % res["estudio"])
    print("Volumen (STEP)   : %.1f mm^3  (esperado 163870.6)" % res["volumen_mm3"])
    print("Nodos de malla   : %d" % res["n_nodos"])
    print("-" * 62)
    print("u_max FEM        : %.3f mm" % res["u_max_mm"])
    print("delta Navier     : %.3f mm" % res["delta_navier_mm"])
    print("mises_max FEM    : %.2f MPa" % res["mises_max_mpa"])
    print("sigma Navier     : %.2f MPa" % res["sigma_navier_mpa"])
    print("SF vs A36 (Sy=%.0f): %.1f" % (res["fy_mpa"], res["fy_mpa"] / res["sigma_navier_mpa"]))
    print("-" * 62)
    print("S3 u_max   (±20%%): %s" % ("PASA" if res["ok_u"] else "FALLA"))
    print("S3 mises   (±20%%): %s" % ("PASA" if res["ok_sigma"] else "FALLA"))

    ok = res["ok_u"] and res["ok_sigma"] and res["volumen_mm3"] > 0
    print("M1 VEREDICTO     : %s" % ("OK" if ok else "FALLA"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
