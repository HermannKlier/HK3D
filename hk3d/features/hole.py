# -*- coding: utf-8 -*-
"""Feature `hole` (S3/S4): agujero cilíndrico en el cuerpo aguas arriba.

Parámetros:
- `diameter` (alias `dia`, `d`): diámetro del agujero en mm;
- `depth`: profundidad en mm (obligatoria salvo con `through`);
- `through`: `True` para agujero pasante (el cilindro se extiende más allá del
  cuerpo en ambos sentidos, sin caras coincidentes);
- `center` (opcional): punto `[x, y, z]` de arranque del agujero;
- `axis` (opcional): dirección `[x, y, z]` del agujero (por defecto +Z).

Si no se pasa `center`/`axis`, se toman del centroide y la normal de la primera
`Ref` de `kind="face"` (la cara del agujero). La forma base es la de la feature
de la primera `Ref` (ver `base.body_shape`).

Depende de: hk3d/features/base.py, hk3d/kernel/shapes.py y el kernel inyectado
en `ApplyContext`.
"""

import math

from ..core.errors import Hk3dError
from ..core.model import Result
from ..kernel.shapes import face_centroid, face_normal
from .base import (
    FeatureImpl,
    body_shape,
    feature_label,
    number_param,
    selector_shapes,
    vector_param,
)

__all__ = ["HoleImpl", "HOLE_IMPL"]

#: Dirección por defecto del agujero cuando no se da `axis` ni cara de apoyo.
DEFAULT_AXIS = (0.0, 0.0, 1.0)


class HoleImpl(FeatureImpl):
    """Agujero cilíndrico (pasante o ciego) sobre un cuerpo."""

    type = "hole"

    def compute(self, ctx):
        body = body_shape(ctx)
        diameter = number_param(ctx, ("diameter", "dia", "d"))
        faces = selector_shapes(ctx, ("face",)) or []
        center = self._center(ctx, faces)
        axis = self._axis(ctx, faces)
        depth = self._depth(ctx, body, center, axis)
        shape = ctx.kernel.hole(body, depth[1], axis, diameter, depth[0])
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={
                "diameter": diameter,
                "depth": depth[0],
                "center": depth[1],
                "axis": axis,
                "through": bool(ctx.params.get("through")),
            },
        )

    @staticmethod
    def _center(ctx, faces):
        if ctx.params.get("center") is not None:
            return vector_param(ctx, "center")
        if faces:
            return face_centroid(faces[0])
        raise Hk3dError(
            "%s necesita 'center' [x, y, z] o una Ref de cara de apoyo" % (feature_label(ctx),)
        )

    @staticmethod
    def _axis(ctx, faces):
        if ctx.params.get("axis") is not None:
            return vector_param(ctx, "axis")
        if faces:
            normal = face_normal(faces[0])
            if normal is not None:
                return tuple(float(component) for component in normal)
        return DEFAULT_AXIS

    @staticmethod
    def _depth(ctx, body, center, axis):
        """Devuelve `(depth, center_efectivo)`.

        Con `through=True` el cilindro arranca por detrás del cuerpo (a una
        diagonal de la caja envolvente) y mide dos diagonales: atraviesa el
        cuerpo completo sin dejar caras coincidentes con las suyas.
        """
        if bool(ctx.params.get("through")):
            bbox = ctx.kernel.bounding_box(body)
            diagonal = math.sqrt(
                (bbox[3] - bbox[0]) ** 2
                + (bbox[4] - bbox[1]) ** 2
                + (bbox[5] - bbox[2]) ** 2
            )
            start = tuple(
                center[index] - axis[index] * diagonal for index in range(3)
            )
            return (2.0 * diagonal, start)
        return (number_param(ctx, ("depth",)), center)


HOLE_IMPL = HoleImpl()
