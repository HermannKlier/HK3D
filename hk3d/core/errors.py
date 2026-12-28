# -*- coding: utf-8 -*-
"""Excepciones del núcleo de HK3D.

Jerarquía única para que ningún módulo invente excepciones ad hoc.
Contrato compartido por core/ y kernel/ (ver docs/EJECUCION.md).
"""


class Hk3dError(Exception):
    """Base de todas las excepciones de HK3D."""


class InvalidFormat(Hk3dError):
    """Documento ilegible o con `format` distinto de hk3d/1."""


class CycleError(Hk3dError):
    """El grafo de features tiene un ciclo."""


class BrokenReference(Hk3dError):
    """Una Ref no se pudo resolver a una sub-forma (nunca en silencio)."""

    def __init__(self, feature_id, topo_id, kind="face", reason="not_found"):
        self.feature_id = feature_id
        self.topo_id = topo_id
        self.kind = kind
        self.reason = reason
        super().__init__(
            "referencia rota (%s): feature_id=%s topo_id=%s reason=%s"
            % (kind, feature_id, topo_id, reason)
        )


class ExpressionError(Hk3dError):
    """Expresión de parámetro inválida o no permitida."""


class ParameterCycle(Hk3dError):
    """Un parámetro se referencia a sí mismo, directa o indirectamente."""


class KernelError(Hk3dError):
    """Operación de kernel fallida o geometría resultante inválida."""

    def __init__(self, operation, diagnosis=""):
        self.operation = operation
        self.diagnosis = diagnosis
        super().__init__("kernel '%s': %s" % (operation, diagnosis))
