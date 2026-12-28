# -*- coding: utf-8 -*-
"""Verificación analítica de viga/lámina (S5 de M5).

Solución de Navier del cantilever con carga puntual en la punta:

    δ = P·L³ / (3·E·I)        σ = P·L·(h/2) / I        I = b·h³ / 12

Compara contra el resultado numérico con tolerancia ±20 % y, si no cierra,
deja una advertencia con el valor analítico, el numérico y el porcentaje:
el fallo no se oculta.
"""

#: Tolerancia relativa de aceptación (20 %).
TOLERANCIA = 0.20


def navier_cantilever(largo, ancho, alto, carga, E, fy=None):
    """Valores analíticos del cantilever (mm, N, MPa)."""
    largo = float(largo)
    ancho = float(ancho)
    alto = float(alto)
    carga = float(carga)
    E = float(E)
    inercia = ancho * alto ** 3 / 12.0
    delta = carga * largo ** 3 / (3.0 * E * inercia)
    sigma = carga * largo * (alto / 2.0) / inercia
    datos = {
        "delta_navier_mm": delta,
        "sigma_navier_mpa": sigma,
        "inercia_mm4": inercia,
    }
    if fy is not None:
        datos["sf_navier"] = float(fy) / sigma if sigma > 0 else float("inf")
    return datos


def verify(resultado, *, largo, ancho, alto, carga, E, fy=None, tolerancia=TOLERANCIA):
    """Compara `resultado` (u_max_mm, mises_max_mpa) contra Navier."""
    analitico = navier_cantilever(largo, ancho, alto, carga, E, fy=fy)
    u_num = float(resultado["u_max_mm"])
    s_num = float(resultado["mises_max_mpa"])
    delta = analitico["delta_navier_mm"]
    sigma = analitico["sigma_navier_mpa"]
    dev_u = abs(u_num - delta) / delta * 100.0 if delta > 0 else float("inf")
    dev_s = abs(s_num - sigma) / sigma * 100.0 if sigma > 0 else float("inf")
    ok = dev_u <= tolerancia * 100.0 and dev_s <= tolerancia * 100.0
    advertencias = []
    if dev_u > tolerancia * 100.0:
        advertencias.append(
            "u_max fuera de tolerancia: numérico %.4f mm vs analítico %.4f mm (%.1f %%, tolerancia %.0f %%)"
            % (u_num, delta, dev_u, tolerancia * 100.0)
        )
    if dev_s > tolerancia * 100.0:
        advertencias.append(
            "von Mises fuera de tolerancia: numérico %.3f MPa vs analítico %.3f MPa (%.1f %%, tolerancia %.0f %%)"
            % (s_num, sigma, dev_s, tolerancia * 100.0)
        )
    salida = dict(analitico)
    salida.update(
        {
            "u_num_mm": u_num,
            "mises_num_mpa": s_num,
            "dev_u_pct": dev_u,
            "dev_mises_pct": dev_s,
            "ok": bool(ok),
            "warnings": advertencias,
        }
    )
    return salida
