# -*- coding: utf-8 -*-
"""Loop de reparación con el error real de recompute (S3 de M7).

`build_document(nl_text, translator, max_attempts=3)` traduce el texto a DSL,
valida y recomputa; si falla, devuelve al traductor el error estructurado
(`type`, `message`, `feature_id`, `topo_id`, `params`) y vuelve a intentar,
guardando cada intento en el registro `attempts`.
"""

from dataclasses import dataclass, field

from ..core.errors import Hk3dError
from ..core.graph import recompute
from ..core.model import Document
from ..kernel.occ import OccBackend
from . import feature_dsl


@dataclass
class BuildResult:
    """Resultado del loop: documento, intentos, veredicto y error final."""

    document: object = None
    attempts: list = field(default_factory=list)
    ok: bool = False
    final_error: object = None
    attempts_count: int = 0


def _error_estructurado(exc, dsl, documento=None):
    """Error del núcleo en forma reinyectable al traductor."""
    feature_id = getattr(exc, "feature_id", None)
    params = getattr(exc, "params", None)
    if params is not None:
        params = dict(params)
    if feature_id is not None and documento is not None:
        feature = documento.features.get(feature_id)
        if feature is not None:
            params = dict(feature.params or {})
    if params is None and isinstance(dsl, dict) and feature_id:
        for espec in dsl.get("features") or []:
            if isinstance(espec, dict) and espec.get("id") == feature_id:
                params = dict(espec.get("params") or {})
    return {
        "type": type(exc).__name__,
        "message": str(exc),
        "feature_id": feature_id,
        "topo_id": getattr(exc, "topo_id", None),
        "params": params,
    }


def build_document(nl_text, translator, max_attempts=3, kernel=None):
    """Traduce, valida y recomputa con reparación acotada a `max_attempts`.

    `translator(nl_text, error)` devuelve el DSL; `error` es `None` en el
    primer intento y el error estructurado del intento anterior después.
    """
    kernel = kernel or OccBackend()
    attempts = []
    error = None
    documento = None
    for numero in range(1, int(max_attempts) + 1):
        dsl = translator(nl_text, error)
        registro = {"attempt": numero, "dsl": dsl, "ok": False, "error": None}
        try:
            documento = feature_dsl.build_document(dsl)
            recompute(documento, kernel, raise_broken=True)
        except (Hk3dError, feature_dsl.ValidationError) as exc:
            error = _error_estructurado(exc, dsl, documento)
            registro["error"] = error
            attempts.append(registro)
            documento = None
            continue
        registro["ok"] = True
        attempts.append(registro)
        return BuildResult(
            document=documento,
            attempts=attempts,
            ok=True,
            final_error=None,
            attempts_count=numero,
        )
    return BuildResult(
        document=None,
        attempts=attempts,
        ok=False,
        final_error=error,
        attempts_count=len(attempts),
    )
