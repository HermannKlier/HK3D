# -*- coding: utf-8 -*-
"""Feature `boolean` (S3): operación booleana entre dos cuerpos aguas arriba.

Parámetros:
- `operation` (alias `op`, `boolean`): dict con el tipo de operación, porque el
  núcleo evalúa los string de primer nivel como expresión numérica:
  `{"kind": "cut"}` | `{"kind": "fuse"}` | `{"kind": "common"}` (por defecto
  `cut`).

Entradas: dos `Ref` a las features operando (el orden de `ctx.refs` define `a` y
`b`: `a` es el primero). Las `Ref` no se resuelven a sub-formas: los operandos
son los cuerpos completos.

Depende de: hk3d/features/base.py y el kernel inyectado en `ApplyContext`.
"""

from ..core.model import Result
from .base import FeatureImpl, geometry_inputs, text_option

__all__ = ["BooleanImpl", "BOOLEAN_IMPL", "OPERATIONS"]

#: Operaciones booleanas soportadas (lista cerrada del kernel).
OPERATIONS = ("fuse", "cut", "common")


class BooleanImpl(FeatureImpl):
    """Unión, corte o intersección de dos cuerpos."""

    type = "boolean"

    def compute(self, ctx):
        kind = text_option(ctx, ("operation", "op", "boolean"), default="cut", choices=OPERATIONS)
        operands = geometry_inputs(ctx)
        first = operands[0] if len(operands) > 0 else None
        second = operands[1] if len(operands) > 1 else None
        # Con menos de dos operandos el kernel lanza KernelError("boolean", ...).
        shape = ctx.kernel.boolean(kind, first, second)
        return Result(
            shape=shape,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"kind": kind, "operands": len(operands)},
        )


BOOLEAN_IMPL = BooleanImpl()
