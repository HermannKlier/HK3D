# -*- coding: utf-8 -*-
"""Componentes instanciados con placement (S1 de M8).

- `Placement`: transformación rígida (traslación en mm + rotación XYZ en
  grados, intrínseca X→Y→Z) que se convierte a matriz 4×4.
- `Part`: un `Document` recomputable; varias `Component` pueden referenciar
  el mismo `part_id` sin copiar la geometría.
- `Assembly`: partes + componentes + joints. Se serializa dentro del formato
  `hk3d/1` (raíz `{"format": "hk3d/1", "assembly": {...}}`).
"""

import json
import math
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..core.errors import Hk3dError, InvalidFormat
from ..core.graph import recompute
from ..core.model import Document
from ..core.serialize import FORMAT


class AssemblyError(Hk3dError):
    """Ensamble inválido: ciclo de joints, componente desconocido, etc."""


def _rotacion_x(angulo):
    c, s = math.cos(math.radians(angulo)), math.sin(math.radians(angulo))
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def _rotacion_y(angulo):
    c, s = math.cos(math.radians(angulo)), math.sin(math.radians(angulo))
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def _rotacion_z(angulo):
    c, s = math.cos(math.radians(angulo)), math.sin(math.radians(angulo))
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


@dataclass
class Placement:
    """Transformación rígida: traslación (mm) + rotación XYZ (deg)."""

    translation: tuple = (0.0, 0.0, 0.0)
    rotation: tuple = (0.0, 0.0, 0.0)

    def matriz(self):
        """Matriz 4×4: R = Rz · Ry · Rx y traslación en la última columna."""
        rx, ry, rz = (float(v) for v in self.rotation)
        rotacion = _rotacion_z(rz).dot(_rotacion_y(ry)).dot(_rotacion_x(rx))
        matriz = np.eye(4)
        matriz[:3, :3] = rotacion
        matriz[:3, 3] = [float(v) for v in self.translation]
        return matriz

    def aplicar(self, punto):
        """Punto transformado por el placement."""
        matriz = self.matriz()
        vector = np.array([float(punto[0]), float(punto[1]), float(punto[2]), 1.0])
        resultado = matriz.dot(vector)
        return (float(resultado[0]), float(resultado[1]), float(resultado[2]))

    def componer(self, otro):
        """`otro` aplicado después de `self`."""
        matriz = otro.matriz().dot(self.matriz())
        traslacion = tuple(float(v) for v in matriz[:3, 3])
        return Placement(traslacion, _euler_xyz(matriz[:3, :3]))

    def to_dict(self):
        return {
            "translation": [float(v) for v in self.translation],
            "rotation": [float(v) for v in self.rotation],
        }

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            tuple(float(v) for v in data.get("translation", (0.0, 0.0, 0.0))),
            tuple(float(v) for v in data.get("rotation", (0.0, 0.0, 0.0))),
        )


def _euler_xyz(matriz):
    """Ángulos XYZ (deg) de una matriz de rotación 3×3 (Rz·Ry·Rx)."""
    ry = math.asin(max(-1.0, min(1.0, -matriz[2, 0])))
    if abs(matriz[2, 0]) < 1.0 - 1e-12:
        rx = math.atan2(matriz[2, 1], matriz[2, 2])
        rz = math.atan2(matriz[1, 0], matriz[0, 0])
    else:  # gimbal lock
        rx = math.atan2(-matriz[1, 2], matriz[1, 1])
        rz = 0.0
    return (math.degrees(rx), math.degrees(ry), math.degrees(rz))


class Part(object):
    """Pieza recomputable (envuelve un `Document`)."""

    def __init__(self, part_id=None, document=None, name=""):
        self.id = part_id or str(uuid.uuid4())
        self.document = document if document is not None else Document(name=name or self.id)
        self.name = name or self.document.name

    def shape(self, kernel):
        """Geometría vigente del `Document` (última feature con forma)."""
        reporte = recompute(self.document, kernel)
        for feature_id in reversed(list(reporte)):
            shape = reporte[feature_id].shape
            if shape is not None and not isinstance(shape, (list, tuple, dict)):
                return shape
        raise AssemblyError("la parte %r no produjo geometría" % (self.id,))

    def to_dict(self):
        return {"id": self.id, "name": self.name, "document": self.document.to_dict()}

    @classmethod
    def from_dict(cls, data):
        documento = Document.from_dict(data.get("document") or {})
        return cls(data.get("id"), documento, data.get("name") or "")


class Component(object):
    """Instancia de una parte con su placement."""

    def __init__(self, part_id, placement=None, id=None, name=""):
        self.id = id or str(uuid.uuid4())
        self.part_id = part_id
        self.placement = placement if placement is not None else Placement()
        self.name = name

    def to_dict(self):
        return {
            "id": self.id,
            "part_id": self.part_id,
            "name": self.name,
            "placement": self.placement.to_dict(),
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            data.get("part_id"),
            Placement.from_dict(data.get("placement")),
            data.get("id"),
            data.get("name") or "",
        )


class Assembly(object):
    """Ensamble: partes, componentes y joints."""

    def __init__(self, name="ensamble", id=None):
        self.id = id or str(uuid.uuid4())
        self.name = name
        self.parts = {}
        self.components = {}
        self.joints = []
        self.ground = None

    # ------------------------------------------------------------ altas ---

    def add_part(self, part_id, document, name=""):
        parte = Part(part_id, document, name)
        self.parts[parte.id] = parte
        return parte

    def add_component(self, part_id, placement=None, id=None, name=""):
        if part_id not in self.parts:
            raise AssemblyError("componente %r apunta a una parte inexistente: %r" % (id, part_id))
        componente = Component(part_id, placement, id, name)
        self.components[componente.id] = componente
        return componente

    def add_joint(self, joint):
        self.joints.append(joint)
        return joint

    # --------------------------------------------------------- geometría ---

    def shape_of(self, component_id, kernel):
        """Forma global del componente (la de su parte, transformada)."""
        if component_id not in self.components:
            raise AssemblyError("componente desconocido: %r" % (component_id,))
        componente = self.components[component_id]
        if componente.part_id not in self.parts:
            raise AssemblyError("parte desconocida: %r" % (componente.part_id,))
        shape = self.parts[componente.part_id].shape(kernel)
        matriz = componente.placement.matriz()
        if np.allclose(matriz, np.eye(4), atol=1e-12):
            return shape
        return _transformar(shape, matriz)

    # --------------------------------------------------------- serializar ---

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "ground": self.ground,
            "parts": [parte.to_dict() for parte in self.parts.values()],
            "components": [c.to_dict() for c in self.components.values()],
            "joints": [j.to_dict() for j in self.joints],
        }

    @classmethod
    def from_dict(cls, data):
        ensamble = cls(data.get("name") or "ensamble", data.get("id"))
        ensamble.ground = data.get("ground")
        for parte in data.get("parts") or []:
            ensamble.parts[parte["id"]] = Part.from_dict(parte)
        for entrada in data.get("components") or []:
            componente = Component.from_dict(entrada)
            ensamble.components[componente.id] = componente
        from .joint import Joint

        for entrada in data.get("joints") or []:
            ensamble.joints.append(Joint.from_dict(entrada))
        return ensamble


def _transformar(shape, matriz):
    """Aplica una matriz 4×4 al shape con OCCT (BRepBuilderAPI_Transform)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    trsf = gp_Trsf()
    trsf.SetValues(
        float(matriz[0, 0]), float(matriz[0, 1]), float(matriz[0, 2]), float(matriz[0, 3]),
        float(matriz[1, 0]), float(matriz[1, 1]), float(matriz[1, 2]), float(matriz[1, 3]),
        float(matriz[2, 0]), float(matriz[2, 1]), float(matriz[2, 2]), float(matriz[2, 3]),
    )
    copia = BRepBuilderAPI_Transform(shape, trsf, True)
    return copia.Shape()


def save_assembly(assembly, path):
    """Escribe el ensamble en `hk3d/1` (JSON UTF-8)."""
    ruta = Path(path)
    ruta.write_text(
        json.dumps({"format": FORMAT, "assembly": assembly.to_dict()}, indent=2),
        encoding="utf-8",
    )
    return ruta


def load_assembly(path):
    """Lee un ensamble de un archivo `hk3d/1`; formato inválido → InvalidFormat."""
    ruta = Path(path)
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as exc:
        raise InvalidFormat("no se pudo leer el ensamble %s: %s" % (ruta, exc))
    if not isinstance(datos, dict) or datos.get("format") != FORMAT:
        raise InvalidFormat(
            "formato inválido en %s: se esperaba %r" % (ruta, FORMAT)
        )
    if "assembly" not in datos:
        raise InvalidFormat("%s no contiene un ensamble" % ruta)
    return Assembly.from_dict(datos["assembly"])
