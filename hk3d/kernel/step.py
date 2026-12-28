# -*- coding: utf-8 -*-
"""Export/import STEP con reimport validado (M3: S5).

Envuelve `export_step`/`import_step` del kernel inyectado (protocolo
`hk3d/kernel/backend.py`; por defecto `hk3d/kernel/occ.py::OccBackend`) y
verifica el viaje de ida y vuelta:

1. el shape reimportado debe pasar `kernel.validate(shape) is True`;
2. debe tener el mismo número de sólidos que el original;
3. su volumen debe coincidir dentro de `ROUND_TRIP_REL_TOL` relativo (1e-6).

Si alguna condición no se cumple se lanza `StepRoundTripError` con el volumen
original y el reimportado. Los errores del kernel (`KernelError`) se propagan
sin envolver.

Uso típico (S6):

    reimported = export_step(shape, "viga.step", kernel=kernel)

devuelve el shape reimportado, listo para usarse como entrada de features
posteriores.

Depende de: hk3d/core/errors.py y de `hk3d/kernel/shapes.py` (conteo de sólidos).
"""

from ..core.errors import Hk3dError
from .shapes import unique_subshapes

__all__ = [
    "ROUND_TRIP_REL_TOL",
    "StepRoundTripError",
    "check_round_trip",
    "count_solids",
    "export_step",
    "import_step",
]

#: Tolerancia relativa entre el volumen original y el reimportado (1e-6).
ROUND_TRIP_REL_TOL = 1e-6


class StepRoundTripError(Hk3dError):
    """El STEP reimportado no reproduce la geometría original (S5)."""

    def __init__(
        self,
        original_volume,
        reimported_volume,
        path=None,
        reason="",
        solids=None,
    ):
        self.original_volume = float(original_volume)
        self.reimported_volume = float(reimported_volume)
        self.path = None if path is None else str(path)
        self.reason = str(reason)
        self.solids = solids
        message = "reimport STEP inválido: %s (volumen original %.6f mm3, reimportado %.6f mm3" % (
            self.reason or "no reproduce la geometría original",
            self.original_volume,
            self.reimported_volume,
        )
        if solids is not None:
            message += ", sólidos %d -> %d" % (solids[0], solids[1])
        if self.path is not None:
            message += ", archivo %s" % (self.path,)
        message += ")"
        super().__init__(message)


def _default_kernel():
    """Backend OCCT del kernel (import perezoso para no cargar OCP al importar)."""
    from .occ import OccBackend

    return OccBackend()


def count_solids(shape):
    """Cantidad de sólidos del shape (0 si es nulo o no tiene sólidos)."""
    if shape is None:
        return 0
    try:
        return len(unique_subshapes(shape, "solid"))
    except Exception:
        return 0


def check_round_trip(
    shape,
    reimported,
    kernel=None,
    rel_tol=ROUND_TRIP_REL_TOL,
    path=None,
):
    """Valida el shape reimportado contra el original y devuelve el reimportado.

    Exige `kernel.validate(reimported) is True`, el mismo número de sólidos y el
    volumen igual dentro de `rel_tol` relativo; si no, lanza `StepRoundTripError`
    con el volumen original y el reimportado.
    """
    kernel = kernel or _default_kernel()
    original_volume = float(kernel.volume(shape))
    reimported_volume = float(kernel.volume(reimported))
    solids = (count_solids(shape), count_solids(reimported))
    if kernel.validate(reimported) is not True:
        raise StepRoundTripError(
            original_volume,
            reimported_volume,
            path=path,
            reason="validate() no es True",
            solids=solids,
        )
    if solids[0] != solids[1]:
        raise StepRoundTripError(
            original_volume,
            reimported_volume,
            path=path,
            reason="el número de sólidos cambió",
            solids=solids,
        )
    scale = max(abs(original_volume), abs(reimported_volume), 1e-12)
    if abs(original_volume - reimported_volume) > float(rel_tol) * scale:
        raise StepRoundTripError(
            original_volume,
            reimported_volume,
            path=path,
            reason="el volumen cambió más de %.1e relativo" % (float(rel_tol),),
            solids=solids,
        )
    return reimported


def export_step(shape, path, kernel=None, rel_tol=ROUND_TRIP_REL_TOL):
    """Exporta `shape` a STEP, lo reimporta y valida el viaje de ida y vuelta.

    Devuelve el shape reimportado. Lanza `StepRoundTripError` si el reimport no
    pasa `validate()`, cambia el número de sólidos o no conserva el volumen.
    """
    kernel = kernel or _default_kernel()
    kernel.export_step(shape, path)
    reimported = kernel.import_step(path)
    return check_round_trip(shape, reimported, kernel=kernel, rel_tol=rel_tol, path=path)


def import_step(path, kernel=None):
    """Lee un STEP y exige que el shape importado pase `validate()`."""
    kernel = kernel or _default_kernel()
    shape = kernel.import_step(path)
    if kernel.validate(shape) is not True:
        raise StepRoundTripError(
            0.0,
            float(kernel.volume(shape)),
            path=path,
            reason="validate() no es True",
        )
    return shape
