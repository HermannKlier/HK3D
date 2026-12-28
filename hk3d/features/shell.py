# -*- coding: utf-8 -*-
"""Feature `shell` (S3/S4): vacía el sólido con pared de espesor constante.

Parámetros:
- `thickness` (alias `t`): espesor de pared en mm.

Entradas: la forma base es la de la feature de la primera `Ref` (ver
`base.body_shape`); las `Ref` de `kind="face"` son las caras que se abren
(se eliminan). Sin `Ref` de cara el cuerpo queda hueco y cerrado.

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, body_shape, number_param, selector_shapes

__all__ = ["ShellImpl", "SHELL_IMPL"]


class ShellImpl(FeatureImpl):
    """Vaciado de un sólido con espesor de pared y caras de abertura."""

    type = "shell"

    def compute(self, ctx):
        body = body_shape(ctx)
        faces = selector_shapes(ctx, ("face",))
        thickness = number_param(ctx, ("thickness", "t"))
        shape = ctx.kernel.shell(body, thickness, faces)
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"thickness": thickness, "open_faces": None if faces is None else len(faces)},
        )


SHELL_IMPL = ShellImpl()
