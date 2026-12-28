# -*- coding: utf-8 -*-
"""Lector del .frd de CalculiX (formato ASCII de columnas fijas).

Estructura del archivo (bloques de resultados nodales):
    -4  <NOMBRE>  <ncomp> ...        -> abre un bloque de resultados
    -5  <comp> ...                   -> cabeceras de componentes (nombres)
    -1  <id_nodo><v1><v2><v3>        -> dato: id (10 cols) + valores E12.5
    -5  <v4><v5><v6>                 -> continuación del nodo anterior
    -3                              -> fin del bloque

Cada valor ocupa 12 columnas; los valores negativos van pegados al
anterior, por eso se parsea por posición y no con split().
"""

def _flotantes(linea):
    """Extrae los valores E12.5 de una línea de datos (desde la col. 13)."""
    valores = []
    cuerpo = linea.rstrip("\n")
    for ini in range(13, len(cuerpo), 12):
        campo = cuerpo[ini:ini + 12]
        if not campo.strip():
            break
        valores.append(float(campo))
    return valores


def leer_bloques(frd_path):
    """Devuelve {nombre_bloque: {id_nodo: [componentes]}} del último step.

    Solo bloques con datos por nodo (DISP, STRESS, ...). Las cabeceras -5
    se distinguen de las continuaciones -5 porque estas últimas aparecen
    después del primer dato -1 del bloque.
    """
    bloques = {}
    with open(frd_path, "r", encoding="latin-1") as fh:
        nombre = None
        en_cabecera = False
        nodo_actual = None
        for linea in fh:
            if linea.startswith(" -4"):
                # " -4  DISP        4    1" -> nombre en 3:13, ncomp en 13:18
                nombre = linea[3:13].strip()
                bloques.setdefault(nombre, {})
                en_cabecera = True
                nodo_actual = None
            elif linea.startswith(" -1") and nombre is not None:
                en_cabecera = False
                # " -1" + id (10 cols) + valores de 12 cols desde la 13
                nid = int(linea[3:13])
                bloques[nombre][nid] = _flotantes(linea)
                nodo_actual = nid
            elif linea.startswith(" -5") and nombre is not None and not en_cabecera:
                if nodo_actual is not None:
                    bloques[nombre][nodo_actual].extend(_flotantes(linea))
            elif linea.startswith(" -3"):
                nombre = None
                nodo_actual = None
    return bloques


def resultados_maximos(frd_path):
    """u_max (norma de D1-D3) y von Mises max del último step.

    Devuelve dict con u_max_mm, mises_max_mpa y n_nodos.
    """
    bloques = leer_bloques(frd_path)

    if "DISP" not in bloques or not bloques["DISP"]:
        raise RuntimeError("Bloque DISP no encontrado en %s" % frd_path)
    u_max = 0.0
    for vals in bloques["DISP"].values():
        u_norma = (vals[0] ** 2 + vals[1] ** 2 + vals[2] ** 2) ** 0.5
        if u_norma > u_max:
            u_max = u_norma

    if "STRESS" not in bloques or not bloques["STRESS"]:
        raise RuntimeError("Bloque STRESS no encontrado en %s" % frd_path)
    mises_max = 0.0
    for v in bloques["STRESS"].values():
        if len(v) < 6:
            raise RuntimeError("STRESS con menos de 6 componentes: %r" % (v,))
        sxx, syy, szz, sxy, syz, szx = v[:6]
        mises = (
            0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2)
            + 3.0 * (sxy ** 2 + syz ** 2 + szx ** 2)
        ) ** 0.5
        if mises > mises_max:
            mises_max = mises

    return {
        "u_max_mm": u_max,
        "mises_max_mpa": mises_max,
        "n_nodos": len(bloques["DISP"]),
    }
