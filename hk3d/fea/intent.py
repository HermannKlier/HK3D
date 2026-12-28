# -*- coding: utf-8 -*-
"""Intención de FEA (S3 y S7 de M5): concentradores de tensión e idealización.

- `idealize(shape)`: clasifica la pieza por esbeltez (espesor mínimo sobre
  dimensión máxima). Razón ≤ 0.2 → viga (o lámina) en vez de sólido.
- `concentradores(shape, mesh_size)`: devuelve esferas de refinamiento
  `(x, y, z, radio, tamaño)` en los radios de acuerdo (caras cilíndricas de
  fillet) y en los bordes de las caras de apoyo/carga.
"""

from ..kernel import shapes as _shapes

#: Razón espesor/dimensión máxima por debajo de la cual se idealiza.
RATIO_MAX = 0.2

#: Esbeltez (largo / segunda dimensión) a partir de la cual es viga y no lámina.
ESBELTEZ_VIGA = 5.0

#: Fracción del tamaño global pedida en la banda del concentrador (≤ 0.25).
RATIO_REFINAMIENTO = 0.25

#: Radio máximo (mm) de una cara cilíndrica considerada fillet.
RADIO_FILLET_MAX = 50.0


def _dims(shape):
    xmin, ymin, zmin, xmax, ymax, zmax = _shapes.shape_bbox(shape)
    return (xmax - xmin, ymax - ymin, zmax - zmin)


def idealize(shape, ratio_max=RATIO_MAX, esbeltez_viga=ESBELTEZ_VIGA):
    """Clasifica la pieza: `"solid"`, `"beam"` o `"shell"` + razón y medidas."""
    dims = _dims(shape)
    ordenadas = sorted(dims, reverse=True)
    mayor = ordenadas[0] if ordenadas[0] > 0 else 1.0
    razon = ordenadas[2] / mayor
    if razon > ratio_max:
        tipo = "solid"
    elif ordenadas[0] >= esbeltez_viga * ordenadas[1]:
        tipo = "beam"
    else:
        tipo = "shell"
    return {
        "idealization": tipo,
        "ratio": razon,
        "dims": dims,
        "ratio_max": ratio_max,
    }


def _radio_cilindro(cara):
    """Radio del cilindro de una cara cilíndrica (o None)."""
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_Cylinder

        adaptador = BRepAdaptor_Surface(cara)
        if adaptador.GetType() != GeomAbs_Cylinder:
            return None
        return float(adaptador.Cylinder().Radius())
    except Exception:
        return None


def concentradores(shape, mesh_size, ratio=RATIO_REFINAMIENTO, radio_max=RADIO_FILLET_MAX):
    """Esferas de refinamiento `(x, y, z, radio, tamaño)` en los concentradores.

    Detecta las caras cilíndricas de acuerdo (fillet) y les pone una banda de
    tamaño `ratio * mesh_size`. Devuelve una lista de tuplas; puede ser vacía.
    """
    mesh_size = float(mesh_size)
    tamano_local = ratio * mesh_size
    esferas = []
    for cara in _shapes.unique_subshapes(shape, "face"):
        radio = _radio_cilindro(cara)
        if radio is None or radio <= 0.0 or radio > radio_max:
            continue
        cx, cy, cz = _shapes.face_centroid(cara)
        esferas.append((cx, cy, cz, max(3.0 * radio, 1.5 * mesh_size), tamano_local))
    return esferas


def local_sizes(shape, mesh_size, ratio=RATIO_REFINAMIENTO):
    """Alias de `concentradores` con el nombre que usa `Study`."""
    return concentradores(shape, mesh_size, ratio=ratio)
