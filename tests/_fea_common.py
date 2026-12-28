# -*- coding: utf-8 -*-
"""Helper común de los tests de FEA (M5): arma la viga M3 y sus `Ref`."""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from examples.viga_parametrica import build_viga_document  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.features.base import document_topo  # noqa: E402
from hk3d.kernel import shapes as _shapes  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402

#: Centros de las caras de apoyo (z=0) y carga (z=254) de la viga M3.
CENTRO_APOYO = (12.7, 12.7, 0.0)
CENTRO_CARGA = (12.7, 12.7, 254.0)


def viga():
    """Devuelve `(doc, kernel, feature_id, shape)` de la viga M3 (largo en Z)."""
    doc = build_viga_document()[0]
    kernel = OccBackend()
    report = recompute(doc, kernel)
    for fid in reversed(list(report)):
        shape = report[fid].shape
        if shape is not None and not isinstance(shape, (list, tuple, dict)):
            return doc, kernel, fid, shape
    raise AssertionError("la viga M3 no produjo geometría")


def ref_cara(doc, fid, shape, centro):
    """`Ref` a la cara cuyo centro de masa es `centro`."""
    topo = document_topo(doc)
    for tid in topo.ids_of(shape, "face"):
        cara = topo.resolve(fid, tid)
        centro_cara = _shapes.face_centroid(cara)
        if max(abs(centro_cara[i] - centro[i]) for i in range(3)) < 1e-6:
            return Ref(fid, tid, "face")
    raise AssertionError("no se encontró la cara con centro %s" % (centro,))


def estudio_viga(**kwargs):
    """`Study` de la viga M1/M3 (P = 1000 N en -Y, apoyo en z=0)."""
    from hk3d.fea.study import Study

    doc, kernel, fid, shape = viga()
    apoyo = ref_cara(doc, fid, shape, CENTRO_APOYO)
    carga = ref_cara(doc, fid, shape, CENTRO_CARGA)
    parametros = dict(
        doc=doc,
        kernel=kernel,
        feature_ids=[fid],
        loads=[{"type": "force", "ref": carga, "value": 1000.0, "dir": [0, -1, 0]}],
        supports=[{"ref": apoyo, "dofs": [1, 2, 3]}],
        material="A36",
        mesh_size=5.0,
        idealization="solid",
    )
    parametros.update(kwargs)
    return Study(**parametros)
