# -*- coding: utf-8 -*-
"""Joints nativos de HK3D (S2 de M8): revoluta, prismática y cilíndrica.

Un joint vincula dos componentes (`a` fijo, `b` móvil) con un eje. El eje se
da como `axis_origin`/`axis_direction` o como `ref` a una arista o cara
cilíndrica de la parte de `a`, resuelta por `TopoId`.

Grados de libertad por tipo: revoluta 1 (giro), prismática 1 (deslizamiento),
cilíndrica 2 (giro + deslizamiento sobre el mismo eje).
"""

import uuid
from dataclasses import dataclass

from ..core.errors import Hk3dError
from ..core.topo_id import Ref
from ..kernel import shapes as _shapes

#: Grados de libertad que restringe cada tipo de joint.
DOF = {"revolute": 1, "prismatic": 1, "cylindrical": 2}

#: Grados de libertad que quedan libres con un solo joint.
FREE_DOF = {"revolute": 5, "prismatic": 5, "cylindrical": 4}

#: Tipos de joint admitidos.
TIPOS = tuple(DOF)


class JointError(Hk3dError):
    """Joint mal formado (tipo desconocido, eje no resoluble, etc.)."""


@dataclass
class Joint:
    """Vínculo entre dos componentes con un eje."""

    id: str = ""
    type: str = "revolute"
    a: str = ""
    b: str = ""
    axis_origin: tuple = (0.0, 0.0, 0.0)
    axis_direction: tuple = (0.0, 0.0, 1.0)
    value: float = 0.0        # giro (deg) en revoluta/cilíndrica
    sliding: float = 0.0      # deslizamiento (mm) en prismática/cilíndrica
    ref: object = None        # Ref al eje (arista o cara cilíndrica)

    def __post_init__(self):
        if not self.id:
            self.id = str(uuid.uuid4())
        if self.type not in DOF:
            raise JointError(
                "tipo de joint desconocido %r (disponibles: %s)"
                % (self.type, ", ".join(TIPOS))
            )

    # ------------------------------------------------------------- eje ---

    def eje(self, assembly, kernel=None):
        """Devuelve `(origen, direccion)` del eje (unitaria)."""
        if self.ref is not None:
            return self._eje_de_ref(assembly, kernel)
        return (
            tuple(float(v) for v in self.axis_origin),
            _shapes.normalize([float(v) for v in self.axis_direction]),
        )

    def _eje_de_ref(self, assembly, kernel=None):
        from ..features.base import document_topo

        componente = assembly.components.get(self.a)
        if componente is None:
            raise JointError("el joint %r apunta a un componente inexistente: %r" % (self.id, self.a))
        parte = assembly.parts.get(componente.part_id)
        if parte is None:
            raise JointError("el componente %r no tiene parte" % (self.a,))
        topo = document_topo(parte.document)
        ref = self.ref
        if isinstance(ref, dict):
            ref = Ref(ref.get("feature_id"), ref.get("topo_id"), ref.get("kind") or "face")
        subforma = topo.resolve(ref.feature_id, ref.topo_id)
        forma = _shapes.surface_form(subforma)
        if getattr(ref, "kind", "face") == "edge" or forma not in ("plane", "cylinder"):
            puntos = _shapes.edge_endpoints(subforma)
            origen = _shapes.edge_centroid(subforma)
            direccion = [
                puntos[1][i] - puntos[0][i] for i in range(3)
            ]
            return (origen, _shapes.normalize(direccion))
        radio = _radio_eje_cilindro(subforma)
        if radio is None:
            raise JointError(
                "la cara referenciada por el joint %r no es cilíndrica" % (self.id,)
            )
        return radio

    # --------------------------------------------------------- serializar ---

    def to_dict(self):
        datos = {
            "id": self.id,
            "type": self.type,
            "a": self.a,
            "b": self.b,
            "axis_origin": [float(v) for v in self.axis_origin],
            "axis_direction": [float(v) for v in self.axis_direction],
            "value": float(self.value),
            "sliding": float(self.sliding),
        }
        if self.ref is not None:
            if isinstance(self.ref, dict):
                datos["ref"] = self.ref
            else:
                datos["ref"] = {
                    "feature_id": self.ref.feature_id,
                    "topo_id": self.ref.topo_id,
                    "kind": self.ref.kind,
                }
        return datos

    @classmethod
    def from_dict(cls, data):
        datos = dict(data or {})
        ref = datos.pop("ref", None)
        joint = cls(
            id=datos.get("id") or "",
            type=datos.get("type") or "revolute",
            a=datos.get("a") or "",
            b=datos.get("b") or "",
            axis_origin=tuple(datos.get("axis_origin") or (0.0, 0.0, 0.0)),
            axis_direction=tuple(datos.get("axis_direction") or (0.0, 0.0, 1.0)),
            value=float(datos.get("value") or 0.0),
            sliding=float(datos.get("sliding") or 0.0),
        )
        if ref is not None:
            joint.ref = Ref(ref.get("feature_id"), ref.get("topo_id"), ref.get("kind") or "face")
        return joint


def _radio_eje_cilindro(cara):
    """`(origen, direccion)` del eje de una cara cilíndrica (o None)."""
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_Cylinder

        adaptador = BRepAdaptor_Surface(cara)
        if adaptador.GetType() != GeomAbs_Cylinder:
            return None
        cilindro = adaptador.Cylinder()
        eje = cilindro.Axis()
        ubicacion = eje.Location()
        direccion = eje.Direction()
        return (
            (float(ubicacion.X()), float(ubicacion.Y()), float(ubicacion.Z())),
            _shapes.normalize((float(direccion.X()), float(direccion.Y()), float(direccion.Z()))),
        )
    except Exception:
        return None
