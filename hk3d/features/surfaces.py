# -*- coding: utf-8 -*-
"""Features de superficie de HK3D (M12): láminas abiertas, espesor, boolean y NURBS.

Tipos registrados:

- `surface_loft` (S1): loft entre 2+ secciones que devuelve una **lámina** abierta
  (nunca un sólido). Opción anidada `{"ruled": {"value": bool}}`.
- `surface_sweep` (S1): barrido de un perfil 2D por `params["path"]` (lista de puntos
  3D, mínimo 2) que devuelve una lámina abierta.
- `thickness` (S2): espesor de una lámina → sólido.
- `surface_boolean` (S3): cut/fuse/common sobre caras o láminas.
- `sew` (S3): cose N láminas; si cierran, devuelve un sólido.
- `nurbs_surface` (S5): cara NURBS desde una grilla de puntos de control.

Las banderas y opciones se leen con helpers locales que aceptan tanto el `dict`
anidado (`{"ruled": {"value": true}}`, forma canónica de M3) como un booleano o
texto plano, para que un `params={"ruled": False}` no se ignore en silencio
(`features/base.flag_option` sólo lee dicts).
"""

from ..core.errors import Hk3dError
from ..core.model import Result
from .base import (
    FeatureImpl,
    feature_label,
    geometry_inputs,
    is_geometry,
    number_param,
)

__all__ = [
    "SEW_IMPL",
    "SURFACE_BOOLEAN_IMPL",
    "SURFACE_LOFT_IMPL",
    "SURFACE_SWEEP_IMPL",
    "THICKNESS_IMPL",
    "NURBS_SURFACE_IMPL",
    "SewImpl",
    "SurfaceBooleanImpl",
    "SurfaceLoftImpl",
    "SurfaceSweepImpl",
    "ThicknessImpl",
    "NurbsSurfaceImpl",
]


# ------------------------------------------------------------- helpers -----


def flag(ctx, names, default=False):
    """Bandera booleana de `params`: acepta dict anidado o booleano plano."""
    if isinstance(names, str):
        names = (names,)
    for name in names:
        if name not in ctx.params or ctx.params[name] is None:
            continue
        raw = ctx.params[name]
        if isinstance(raw, dict):
            for key in ("value", "flag", "kind", "option", name):
                if key in raw:
                    return bool(raw[key])
            return True
        if isinstance(raw, bool):
            return raw
        raise Hk3dError(
            "parámetro '%s' inválido en %s: %r (se esperaba booleano o dict)"
            % (name, feature_label(ctx), raw)
        )
    return bool(default)


def option(ctx, names, default=None, choices=None):
    """Opción de texto de `params`: acepta dict anidado o texto plano."""
    if isinstance(names, str):
        names = (names,)
    raw = None
    found = False
    for name in names:
        if name not in ctx.params or ctx.params[name] is None:
            continue
        candidate = ctx.params[name]
        if isinstance(candidate, dict):
            for key in ("kind", "value", "option", "type", "name"):
                if key in candidate and candidate[key] is not None:
                    raw = candidate[key]
                    found = True
                    break
        elif isinstance(candidate, str):
            raw = candidate
            found = True
        if found:
            break
    if not found:
        if default is None:
            raise Hk3dError(
                "falta la opción '%s' en %s" % (names[0], feature_label(ctx))
            )
        raw = default
    if not isinstance(raw, str):
        raise Hk3dError(
            "la opción '%s' de %s debe ser texto (recibido %r)"
            % (names[0], feature_label(ctx), raw)
        )
    value = raw.strip().lower()
    if choices is not None and value not in choices:
        raise Hk3dError(
            "opción '%s' inválida en %s: %r (use %s)"
            % (names[0], feature_label(ctx), raw, ", ".join(choices))
        )
    return value


def _lamina_de_entrada(ctx):
    """Forma de entrada para espesor/costura: `params["body"]` o la primera Ref."""
    explicito = ctx.params.get("body")
    feature_id = None
    if isinstance(explicito, dict):
        feature_id = explicito.get("feature_id")
    elif isinstance(explicito, (list, tuple)) and explicito:
        feature_id = explicito[0]
    if feature_id is not None:
        forma = ctx.input_shapes.get(feature_id)
        if forma is None:
            raise Hk3dError(
                "%s declara body=%r pero esa feature no es una entrada"
                % (feature_label(ctx), feature_id)
            )
        return forma
    for ref in ctx.refs:
        forma = ctx.input_shapes.get(getattr(ref, "feature_id", None))
        if forma is not None:
            return forma
    raise Hk3dError("%s necesita una forma de entrada" % (feature_label(ctx),))


def number_option(ctx, names, default=None):
    """Número de `params` que puede venir plano o anidado en un dict."""
    if isinstance(names, str):
        names = (names,)
    for name in names:
        if name not in ctx.params or ctx.params[name] is None:
            continue
        raw = ctx.params[name]
        if isinstance(raw, dict):
            for key in ("value", "number", "kind", "option", name):
                if key in raw and raw[key] is not None:
                    raw = raw[key]
                    break
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise Hk3dError(
                "parámetro '%s' inválido en %s: %r (se esperaba número)"
                % (name, feature_label(ctx), raw)
            )
        return float(raw)
    if default is None:
        raise Hk3dError("falta el parámetro '%s' en %s" % (names[0], feature_label(ctx)))
    return float(default)


def _section_shapes(ctx, operation):
    """Formas de entrada en orden de `ctx.refs` (croquis en XY o cara)."""
    secciones = []
    for ref in ctx.refs:
        forma = ctx.input_shapes.get(getattr(ref, "feature_id", None))
        if forma is not None:
            secciones.append(forma)
    return secciones


# ------------------------------------------------------------ superficies ---


class SurfaceLoftImpl(FeatureImpl):
    """Loft entre 2+ secciones que devuelve una lámina abierta (S1)."""

    type = "surface_loft"

    def compute(self, ctx):
        secciones = _section_shapes(ctx, "surface_loft")
        if len(secciones) < 2:
            raise Hk3dError(
                "%s necesita al menos 2 secciones (recibió %d)"
                % (feature_label(ctx), len(secciones))
            )
        reglado = flag(ctx, ("ruled",), default=False)
        forma = ctx.kernel.loft(secciones, is_solid=False, ruled=reglado)
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"sections": len(secciones), "solid": False, "ruled": bool(reglado)},
        )


class SurfaceSweepImpl(FeatureImpl):
    """Barrido de un perfil 2D por un camino 3D que devuelve una lámina (S1)."""

    type = "surface_sweep"

    def compute(self, ctx):
        perfil = None
        for ref in ctx.refs:
            forma = ctx.input_shapes.get(getattr(ref, "feature_id", None))
            if forma is not None and not isinstance(forma, dict):
                perfil = forma
                break
        if perfil is None:
            perfil = ctx.params.get("profile")
        if perfil is None:
            raise Hk3dError("%s necesita un perfil de entrada" % (feature_label(ctx),))
        camino = ctx.params.get("path")
        if not isinstance(camino, (list, tuple)) or len(camino) < 2:
            raise Hk3dError(
                "%s necesita 'path' con al menos 2 puntos [x, y, z]" % (feature_label(ctx),)
            )
        puntos = []
        for punto in camino:
            if not isinstance(punto, (list, tuple)) or len(punto) != 3:
                raise Hk3dError(
                    "punto de 'path' inválido en %s: %r (se esperaba [x, y, z])"
                    % (feature_label(ctx), punto)
                )
            puntos.append((float(punto[0]), float(punto[1]), float(punto[2])))
        forma = ctx.kernel.surface_sweep(perfil, puntos)
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"solid": False, "path_points": len(puntos)},
        )


class ThicknessImpl(FeatureImpl):
    """Espesor de una lámina o de un croquis plano → sólido (S2)."""

    type = "thickness"

    def compute(self, ctx):
        lamina = _lamina_de_entrada(ctx)
        espesor = number_param(ctx, ("thickness",))
        if espesor <= 0.0:
            raise Hk3dError(
                "espesor inválido en %s: %r (debe ser > 0)"
                % (feature_label(ctx), espesor)
            )
        direccion = option(ctx, ("direction",), default="out", choices=("out", "in"))
        if isinstance(lamina, (list, tuple)):
            # Croquis: perfil 2D cerrado → cara plana → espesor.
            lamina = ctx.kernel.make_face([list(lamina)])
        elif not is_geometry(lamina):
            raise Hk3dError(
                "%s necesita una lámina, una cara o un croquis de entrada"
                % (feature_label(ctx),)
            )
        forma = ctx.kernel.thicken(lamina, espesor, direction=direccion)
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"thickness": espesor, "direction": direccion},
        )


class SurfaceBooleanImpl(FeatureImpl):
    """Boolean (cut/fuse/common) sobre dos caras o láminas (S3)."""

    type = "surface_boolean"

    def compute(self, ctx):
        formas = [s for s in geometry_inputs(ctx)]
        if len(formas) < 2:
            raise Hk3dError(
                "%s necesita dos láminas o caras de entrada (recibió %d)"
                % (feature_label(ctx), len(formas))
            )
        operacion = option(
            ctx, ("operation",), default="cut", choices=("cut", "fuse", "common")
        )
        forma = ctx.kernel.boolean(operacion, formas[0], formas[1])
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"operation": operacion},
        )


class SewImpl(FeatureImpl):
    """Cose N caras o láminas con una tolerancia (S3)."""

    type = "sew"

    def compute(self, ctx):
        formas = geometry_inputs(ctx)
        if not formas:
            raise Hk3dError("%s necesita caras o láminas de entrada" % (feature_label(ctx),))
        tolerancia = number_option(ctx, ("tolerance",), default=1.0e-3)
        if tolerancia <= 0.0:
            raise Hk3dError(
                "tolerancia inválida en %s: %r (debe ser > 0)"
                % (feature_label(ctx), tolerancia)
            )
        forma = ctx.kernel.sew(formas, tolerance=tolerancia)
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={"shapes": len(formas), "tolerance": tolerancia},
        )


class NurbsSurfaceImpl(FeatureImpl):
    """Cara NURBS desde una grilla de puntos de control (S5)."""

    type = "nurbs_surface"

    def compute(self, ctx):
        grilla = ctx.params.get("control_points")
        if not isinstance(grilla, (list, tuple)) or not grilla:
            raise Hk3dError(
                "%s necesita 'control_points' (grilla m×n de [x, y, z])"
                % (feature_label(ctx),)
            )
        grado_u = number_option(ctx, ("degree_u",))
        grado_v = number_option(ctx, ("degree_v",))
        pesos = ctx.params.get("weights")
        forma = ctx.kernel.nurbs_surface(
            grilla, int(grado_u), int(grado_v), weights=pesos
        )
        return Result(
            shape=forma,
            feature_id=ctx.feature.id,
            type=self.type,
            meta={
                "degree_u": int(grado_u),
                "degree_v": int(grado_v),
                "rows": len(grilla),
                "columns": len(grilla[0]) if isinstance(grilla[0], (list, tuple)) else 0,
            },
        )


SURFACE_LOFT_IMPL = SurfaceLoftImpl()
SURFACE_SWEEP_IMPL = SurfaceSweepImpl()
THICKNESS_IMPL = ThicknessImpl()
SURFACE_BOOLEAN_IMPL = SurfaceBooleanImpl()
SEW_IMPL = SewImpl()
NURBS_SURFACE_IMPL = NurbsSurfaceImpl()
