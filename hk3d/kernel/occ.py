# -*- coding: utf-8 -*-
"""Backend de kernel sobre OCCT en proceso (OCP + build123d como API algebraica).

Implementa el protocolo de `hk3d/kernel/backend.py` sin subprocesos: cada
operación construye o modifica un `TopoDS_Shape` y, antes de devolverlo, se
valida con `BRepCheck_Analyzer`; si la geometría resultante es inválida (o la
operación de OCCT no termina), se lanza `KernelError(operation, diagnosis)`.

Depende de: OCP (cadquery-ocp), `hk3d/core/errors.py`,
`hk3d/kernel/{backend,shapes}.py`. No importa build123d: la API de OCP alcanza
y evita otra capa de objetos.
"""

import math
import os

from OCP.BRep import BRep_Tool
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_Transform,
)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism,
    BRepPrimAPI_MakeRevol,
)
from OCP.collections import List_TopoDS_Shape
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import (
    STEPControl_Reader,
    STEPControl_StepModelType,
    STEPControl_Writer,
)
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location

from ..core.errors import KernelError
from .shapes import (
    BBox,
    Point,
    Tessellation,
    bbox_contains,
    edge_length,
    face_area,
    face_centroid,
    face_normal,
    normalize,
    shape_area,
    shape_bbox,
    shape_center_of_mass,
    shape_volume,
    unique_subshapes,
)

__all__ = ["OccBackend"]

_TOL = 1e-7



def _perpendicular_a(direction):
    """Vector unitario perpendicular a `direction` (u = base x d, base canónica)."""
    for base in ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)):
        u = [
            base[1] * direction[2] - base[2] * direction[1],
            base[2] * direction[0] - base[0] * direction[2],
            base[0] * direction[1] - base[1] * direction[0],
        ]
        norma = sum(v * v for v in u) ** 0.5
        if norma > 1e-9:
            return [v / norma for v in u]
    return [1.0, 0.0, 0.0]


class OccBackend(object):
    """Kernel OCCT en proceso (OCP). Cumple `hk3d/kernel/backend.py`."""

    name = "ocp"

    # ----------------------------------------------------------- internos --

    def _diagnose(self, shape):
        """Diagnóstico legible para `KernelError`."""
        if shape is None:
            return "shape nulo"
        try:
            if shape.IsNull():
                return "shape nulo (TopoDS_Shape nulo)"
        except Exception:
            return "shape inválido"
        try:
            faces = unique_subshapes(shape, "face")
            edges = unique_subshapes(shape, "edge")
            return "geometría inválida (BRepCheck_Analyzer.IsValid() == False); %d caras, %d aristas" % (
                len(faces),
                len(edges),
            )
        except Exception as exc:  # pragma: no cover - diagnóstico defensivo
            return "geometría inválida (BRepCheck_Analyzer: %s)" % (exc,)

    def _check(self, operation, shape):
        """Valida la geometría resultante; si es inválida lanza KernelError."""
        if shape is None or shape.IsNull():
            raise KernelError(operation, "la operación no produjo geometría")
        if not BRepCheck_Analyzer(shape).IsValid():
            raise KernelError(operation, self._diagnose(shape))
        return shape

    def _require_positive(self, operation, **values):
        for name, value in values.items():
            if not (float(value) > 0.0) or math.isnan(float(value)):
                raise KernelError(
                    operation, "%s debe ser positivo (recibido %r)" % (name, value)
                )

    # ------------------------------------------------------------ sólidos --

    def make_box(self, dx, dy, dz, origin=(0.0, 0.0, 0.0)):
        """Caja dx x dy x dz con la esquina inferior en `origin`."""
        self._require_positive("make_box", dx=dx, dy=dy, dz=dz)
        ox, oy, oz = (float(v) for v in origin)
        try:
            maker = BRepPrimAPI_MakeBox(
                gp_Pnt(ox, oy, oz), float(dx), float(dy), float(dz)
            )
            maker.Build()
        except Exception as exc:
            raise KernelError("make_box", "OCCT falló: %s" % (exc,))
        if not maker.IsDone():
            raise KernelError("make_box", "BRepPrimAPI_MakeBox no terminó")
        return self._check("make_box", maker.Shape())

    def _profile_face(self, operation, profile, planar="xy"):
        """Convierte un perfil (shape o lista de puntos) en una cara."""
        if profile is None:
            raise KernelError(operation, "perfil nulo")
        if isinstance(profile, (list, tuple)):
            if len(profile) < 3:
                raise KernelError(
                    operation, "el perfil necesita al menos 3 puntos (recibidos %d)" % len(profile)
                )
            polygon = BRepBuilderAPI_MakePolygon()
            for point in profile:
                if planar == "xy":
                    x, y = float(point[0]), float(point[1])
                    polygon.Add(gp_Pnt(x, y, 0.0))
                else:  # "rz": perfil de revolución en el plano XZ
                    radius, height = float(point[0]), float(point[1])
                    polygon.Add(gp_Pnt(radius, 0.0, height))
            polygon.Close()
            wire = polygon.Wire()
            maker = BRepBuilderAPI_MakeFace(wire)
            if not maker.IsDone():
                raise KernelError(operation, "no se pudo construir la cara del perfil")
            return maker.Face()
        return profile

    def make_face(self, loops, operation="make_face"):
        """Cara plana (en XY) con el contorno exterior y sus huecos.

        `loops` es una lista de contornos `[(x, y), ...]`; el primero es el
        exterior y los demás se agregan como huecos.
        """
        if not loops or len(loops[0]) < 3:
            raise KernelError(operation, "hace falta un contorno exterior de >= 3 puntos")

        def alambre(puntos):
            poligono = BRepBuilderAPI_MakePolygon()
            for x, y in puntos:
                poligono.Add(gp_Pnt(float(x), float(y), 0.0))
            poligono.Close()
            return poligono.Wire()

        constructor = BRepBuilderAPI_MakeFace(alambre(loops[0]), True)
        if not constructor.IsDone():
            raise KernelError(operation, "no se pudo construir la cara exterior")
        cara = constructor.Face()
        for hueco in list(loops)[1:]:
            if len(hueco) < 3:
                continue
            # El hueco va con orientación opuesta al contorno exterior (CW).
            con_hueco = BRepBuilderAPI_MakeFace(cara, alambre(list(reversed(hueco))))
            if not con_hueco.IsDone():
                raise KernelError(operation, "no se pudo agregar el hueco a la cara")
            cara = con_hueco.Face()
        return self._check(operation, cara)

    def place(self, shape, origin=(0.0, 0.0, 0.0), normal=(0.0, 0.0, 1.0), x_axis=(1.0, 0.0, 0.0)):
        """Ubica una forma construida en el plano XY sobre el plano dado.

        `origin`, `normal` (eje Z local) y `x_axis` (eje X local) definen el
        plano destino; el eje Y local se completa como `normal x x_axis`.
        """
        from OCP.gp import gp_Trsf

        n = normalize(normal)
        x = normalize(x_axis)
        # Ortogonalizar x contra n y completar la base con y = n x x
        proyeccion = sum(x[i] * n[i] for i in range(3))
        x = normalize([x[i] - proyeccion * n[i] for i in range(3)])
        y = [
            n[1] * x[2] - n[2] * x[1],
            n[2] * x[0] - n[0] * x[2],
            n[0] * x[1] - n[1] * x[0],
        ]
        trsf = gp_Trsf()
        trsf.SetValues(
            float(x[0]), float(y[0]), float(n[0]), float(origin[0]),
            float(x[1]), float(y[1]), float(n[1]), float(origin[1]),
            float(x[2]), float(y[2]), float(n[2]), float(origin[2]),
        )
        copia = BRepBuilderAPI_Transform(shape, trsf, True)
        resultado = copia.Shape()
        try:
            from OCP.TopAbs import TopAbs_FACE
            from OCP.TopoDS import TopoDS

            if resultado.ShapeType() == TopAbs_FACE:
                resultado = TopoDS.Face(resultado)
        except Exception:
            pass
        return self._check("place", resultado)

    def _alambre_de(self, seccion, operation="loft"):
        """Alambre de una sección: lista de puntos (XY) o cara → contorno."""
        if isinstance(seccion, (list, tuple)):
            poligono = BRepBuilderAPI_MakePolygon()
            for punto in seccion:
                poligono.Add(gp_Pnt(float(punto[0]), float(punto[1]), 0.0))
            poligono.Close()
            return poligono.Wire()
        try:
            from OCP.TopAbs import TopAbs_WIRE
            from OCP.TopExp import TopExp_Explorer
            from OCP.TopoDS import TopoDS

            explorador = TopExp_Explorer(seccion, TopAbs_WIRE)
            if explorador.More():
                return TopoDS.Wire(explorador.Current())
        except Exception:
            pass
        raise KernelError(operation, "la sección no tiene contorno utilizable")

    def loft(self, sections, is_solid=True, ruled=False):
        """Sólido/superficie por secciones (loft) a través de 2+ contornos."""
        from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections

        if len(sections) < 2:
            raise KernelError("loft", "hacen falta al menos 2 secciones")
        constructor = BRepOffsetAPI_ThruSections(bool(is_solid), bool(ruled), 1.0e-6)
        for seccion in sections:
            constructor.AddWire(self._alambre_de(seccion, "loft"))
        try:
            constructor.Build()
        except Exception as exc:
            raise KernelError("loft", "OCCT falló: %s" % (exc,))
        if not constructor.IsDone():
            raise KernelError("loft", "BRepOffsetAPI_ThruSections no terminó")
        return self._check("loft", constructor.Shape())

    def sweep(self, profile, path_points):
        """Barre un perfil por un camino (sweep): `path_points` [[x,y,z], ...]."""
        from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe

        if not path_points or len(path_points) < 2:
            raise KernelError("sweep", "el camino necesita al menos 2 puntos")
        cara = self._profile_face("sweep", profile, planar="xy")
        alambre = BRepBuilderAPI_MakePolygon()
        for punto in path_points:
            alambre.Add(gp_Pnt(float(punto[0]), float(punto[1]), float(punto[2])))
        try:
            cañeria = BRepOffsetAPI_MakePipe(alambre.Wire(), cara)
            cañeria.Build()
        except Exception as exc:
            raise KernelError("sweep", "OCCT falló: %s" % (exc,))
        if not cañeria.IsDone():
            raise KernelError("sweep", "BRepOffsetAPI_MakePipe no terminó")
        return self._check("sweep", cañeria.Shape())

    def extrude_profile(self, profile, depth, direction=None):
        """Extruye un perfil (shape o lista de puntos (x, y)) una distancia `depth`."""
        self._require_positive("extrude_profile", depth=depth)
        face = self._profile_face("extrude_profile", profile, planar="xy")
        unit = normalize(direction if direction is not None else (0.0, 0.0, 1.0))
        vector = gp_Vec(unit[0] * float(depth), unit[1] * float(depth), unit[2] * float(depth))
        try:
            maker = BRepPrimAPI_MakePrism(face, vector)
            maker.Build()
        except Exception as exc:
            raise KernelError("extrude_profile", "OCCT falló: %s" % (exc,))
        if not maker.IsDone():
            raise KernelError("extrude_profile", "BRepPrimAPI_MakePrism no terminó")
        return self._check("extrude_profile", maker.Shape())

    def revolve_profile(
        self,
        profile,
        angle_deg=360.0,
        axis_origin=(0.0, 0.0, 0.0),
        axis_direction=(0.0, 0.0, 1.0),
    ):
        """Revoluciona un perfil (shape o lista de puntos (r, z)) alrededor de un eje."""
        self._require_positive("revolve_profile", angle_deg=angle_deg)
        if float(angle_deg) > 360.0:
            raise KernelError("revolve_profile", "angle_deg no puede superar 360")
        direction = normalize(axis_direction)
        origen = tuple(float(v) for v in axis_origin)
        if isinstance(profile, (list, tuple)):
            # El perfil (r, z) se ubica en el plano que CONTIENE el eje: r a lo
            # largo de u (perpendicular al eje) y z a lo largo de la dirección.
            if len(profile) < 3:
                raise KernelError("revolve_profile", "el perfil necesita al menos 3 puntos")
            u = _perpendicular_a(direction)
            poligono = BRepBuilderAPI_MakePolygon()
            for radio, altura in profile:
                poligono.Add(
                    gp_Pnt(
                        origen[0] + float(radio) * u[0] + float(altura) * direction[0],
                        origen[1] + float(radio) * u[1] + float(altura) * direction[1],
                        origen[2] + float(radio) * u[2] + float(altura) * direction[2],
                    )
                )
            poligono.Close()
            constructor = BRepBuilderAPI_MakeFace(poligono.Wire())
            if not constructor.IsDone():
                raise KernelError("revolve_profile", "no se pudo construir la cara del perfil")
            face = constructor.Face()
        else:
            face = profile
        axis = gp_Ax1(
            gp_Pnt(*origen),
            gp_Dir(direction[0], direction[1], direction[2]),
        )
        radians = math.radians(float(angle_deg))
        try:
            maker = BRepPrimAPI_MakeRevol(face, axis, radians, True)
            maker.Build()
        except Exception as exc:
            raise KernelError("revolve_profile", "OCCT falló: %s" % (exc,))
        if not maker.IsDone():
            raise KernelError("revolve_profile", "BRepPrimAPI_MakeRevol no terminó")
        return self._check("revolve_profile", maker.Shape())

    def _edges_or_all(self, operation, shape, edges):
        if edges is None:
            return unique_subshapes(shape, "edge")
        if isinstance(edges, (list, tuple)):
            return list(edges)
        return [edges]

    def fillet(self, shape, edges, radius):
        """Redondea las aristas indicadas (None = todas) con `radius` mm."""
        self._require_positive("fillet", radius=radius)
        selected = self._edges_or_all("fillet", shape, edges)
        if not selected:
            raise KernelError("fillet", "no hay aristas para redondear")
        try:
            maker = BRepFilletAPI_MakeFillet(shape)
            for edge in selected:
                maker.Add(float(radius), edge)
            maker.Build()
        except Exception as exc:
            raise KernelError("fillet", "OCCT falló: %s" % (exc,))
        if not maker.IsDone():
            raise KernelError("fillet", "BRepFilletAPI_MakeFillet no terminó")
        return self._check("fillet", maker.Shape())

    def chamfer(self, shape, edges, distance):
        """Chaflana las aristas indicadas (None = todas) con `distance` mm."""
        self._require_positive("chamfer", distance=distance)
        selected = self._edges_or_all("chamfer", shape, edges)
        if not selected:
            raise KernelError("chamfer", "no hay aristas para chaflanar")
        try:
            maker = BRepFilletAPI_MakeChamfer(shape)
            for edge in selected:
                maker.Add(float(distance), edge)
            maker.Build()
        except Exception as exc:
            raise KernelError("chamfer", "OCCT falló: %s" % (exc,))
        if not maker.IsDone():
            raise KernelError("chamfer", "BRepFilletAPI_MakeChamfer no terminó")
        return self._check("chamfer", maker.Shape())

    def shell(self, shape, thickness, faces=None):
        """Vacía el sólido con pared `thickness` mm, quitando las caras `faces`."""
        self._require_positive("shell", thickness=thickness)
        closing = List_TopoDS_Shape()
        for face in faces or []:
            closing.Append(face)
        try:
            maker = BRepOffsetAPI_MakeThickSolid()
            maker.MakeThickSolidByJoin(shape, closing, -abs(float(thickness)), _TOL)
            maker.Build()
        except Exception as exc:
            raise KernelError("shell", "OCCT falló: %s" % (exc,))
        if not maker.IsDone():
            raise KernelError("shell", "BRepOffsetAPI_MakeThickSolid no terminó")
        return self._check("shell", maker.Shape())

    def boolean(self, kind, a, b):
        """Operación booleana: `kind` en {"fuse", "cut", "common"}."""
        factories = {
            "fuse": BRepAlgoAPI_Fuse,
            "cut": BRepAlgoAPI_Cut,
            "common": BRepAlgoAPI_Common,
        }
        if kind not in factories:
            raise KernelError(
                "boolean", "tipo desconocido %r (use 'fuse', 'cut' o 'common')" % (kind,)
            )
        if a is None or b is None:
            raise KernelError("boolean", "operandos nulos")
        try:
            maker = factories[kind](a, b)
            maker.SetRunParallel(False)
            maker.Build()
        except Exception as exc:
            raise KernelError("boolean", "OCCT falló: %s" % (exc,))
        if not maker.IsDone():
            raise KernelError("boolean", "la operación %s no terminó" % (kind,))
        return self._check("boolean", maker.Shape())

    def hole(self, shape, center, axis, diameter, depth):
        """Agujero cilíndrico de `diameter` y `depth` desde `center` según `axis`."""
        self._require_positive("hole", diameter=diameter, depth=depth)
        direction = normalize(axis)
        frame = gp_Ax2(
            gp_Pnt(*(float(v) for v in center)),
            gp_Dir(direction[0], direction[1], direction[2]),
        )
        try:
            tool = BRepPrimAPI_MakeCylinder(
                frame, float(diameter) / 2.0, float(depth)
            ).Shape()
        except Exception as exc:
            raise KernelError("hole", "no se pudo construir el cilindro: %s" % (exc,))
        return self.boolean("cut", shape, tool)

    def pattern(
        self,
        shape,
        kind,
        count,
        spacing=0.0,
        direction=(1.0, 0.0, 0.0),
        axis_origin=(0.0, 0.0, 0.0),
        axis_direction=(0.0, 0.0, 1.0),
        step_angle_deg=0.0,
    ):
        """Repite `shape` `count` veces (lineal o circular) y fusiona las copias."""
        if int(count) < 1:
            raise KernelError("pattern", "count debe ser >= 1 (recibido %r)" % (count,))
        if kind not in ("linear", "circular"):
            raise KernelError(
                "pattern", "tipo desconocido %r (use 'linear' o 'circular')" % (kind,)
            )
        copies = int(count)
        if copies == 1:
            return self._check("pattern", shape)
        result = shape
        for index in range(1, copies):
            transform = gp_Trsf()
            if kind == "linear":
                unit = normalize(direction)
                step = float(spacing) * index
                transform.SetTranslation(
                    gp_Vec(unit[0] * step, unit[1] * step, unit[2] * step)
                )
            else:
                axis = gp_Ax1(
                    gp_Pnt(*(float(v) for v in axis_origin)),
                    gp_Dir(*normalize(axis_direction)),
                )
                transform.SetRotation(axis, math.radians(float(step_angle_deg) * index))
            try:
                copy = BRepBuilderAPI_Transform(shape, transform, True).Shape()
                maker = BRepAlgoAPI_Fuse(result, copy)
                maker.SetRunParallel(False)
                maker.Build()
            except Exception as exc:
                raise KernelError("pattern", "OCCT falló: %s" % (exc,))
            if not maker.IsDone():
                raise KernelError("pattern", "fusión de la copia %d no terminó" % index)
            result = maker.Shape()
        return self._check("pattern", result)

    def mirror(self, shape, plane_origin=(0.0, 0.0, 0.0), plane_normal=(1.0, 0.0, 0.0)):
        """Copia reflejada de `shape` respecto del plano (no fusiona)."""
        normal = normalize(plane_normal)
        transform = gp_Trsf()
        transform.SetMirror(
            gp_Ax2(
                gp_Pnt(*(float(v) for v in plane_origin)),
                gp_Dir(normal[0], normal[1], normal[2]),
            )
        )
        try:
            mirrored = BRepBuilderAPI_Transform(shape, transform, True).Shape()
        except Exception as exc:
            raise KernelError("mirror", "OCCT falló: %s" % (exc,))
        return self._check("mirror", mirrored)

    # ---------------------------------------------------------- consultas --

    def validate(self, shape):
        """True si OCCT considera válida la geometría; nunca lanza."""
        if shape is None:
            return False
        try:
            if shape.IsNull():
                return False
            return bool(BRepCheck_Analyzer(shape).IsValid())
        except Exception:
            return False

    def volume(self, shape):
        """Volumen en mm³ (positivo)."""
        return shape_volume(shape)

    def area(self, shape):
        """Área total de las caras en mm²."""
        return shape_area(shape)

    def center_of_mass(self, shape):
        """Centro de volumen en mm."""
        return shape_center_of_mass(shape)

    def bounding_box(self, shape):
        """Caja envolvente (xmin, ymin, zmin, xmax, ymax, zmax) en mm."""
        return shape_bbox(shape)

    # -------------------------------------------------------------- E/S ---

    def export_step(self, shape, path):
        """Escribe `shape` como STEP en `path`."""
        directory = os.path.dirname(os.path.abspath(str(path)))
        if directory and not os.path.isdir(directory):
            raise KernelError("export_step", "directorio inexistente: %s" % directory)
        writer = STEPControl_Writer()
        try:
            writer.Transfer(shape, STEPControl_StepModelType.STEPControl_AsIs)
            status = writer.Write(str(path))
        except Exception as exc:
            raise KernelError("export_step", "OCCT falló: %s" % (exc,))
        if status != IFSelect_RetDone:
            raise KernelError("export_step", "escritura STEP fallida (%s)" % (status,))
        return None

    def import_step(self, path):
        """Lee un shape desde un archivo STEP."""
        if not os.path.exists(str(path)):
            raise KernelError("import_step", "archivo inexistente: %s" % path)
        reader = STEPControl_Reader()
        try:
            status = reader.ReadFile(str(path))
        except Exception as exc:
            raise KernelError("import_step", "OCCT falló: %s" % (exc,))
        if status != IFSelect_RetDone:
            raise KernelError("import_step", "lectura STEP fallida (%s)" % (status,))
        reader.TransferRoots()
        shape = reader.OneShape()
        return self._check("import_step", shape)

    # --------------------------------------------------------- teselación --

    def tessellate(self, shape, deflection=0.1, angular_deflection=0.1, topo=None):
        """Tesela `shape` en triángulos, un bloque de vértices por cara.

        Las caras se recorren en orden canónico (clave geométrica), de modo que
        la teselación es determinista. `triangle_topo_ids` lleva el topo_id de
        la cara de origen: los ids registrados en `topo` si se pasa un `TopoId`,
        o `"face-<i>"` en caso contrario.
        """
        faces = unique_subshapes(shape, "face")
        ids = None
        if topo is not None:
            candidate = list(topo.ids_of(shape, "face"))
            if len(candidate) == len(faces):
                ids = candidate
        if ids is None:
            ids = ["face-%d" % index for index in range(len(faces))]

        try:
            mesher = BRepMesh_IncrementalMesh(
                shape, float(deflection), False, float(angular_deflection), False
            )
            mesher.Perform()
        except Exception as exc:
            raise KernelError("tessellate", "OCCT falló: %s" % (exc,))

        vertices = []
        triangles = []
        triangle_topo_ids = []
        for face, topo_id in zip(faces, ids):
            location = TopLoc_Location()
            triangulation = BRep_Tool.Triangulation_s(face, location)
            if triangulation is None:
                continue
            transform = location.Transformation()
            offset = len(vertices)
            for node_index in range(1, triangulation.NbNodes() + 1):
                point = triangulation.Node(node_index).Transformed(transform)
                vertices.append((float(point.X()), float(point.Y()), float(point.Z())))
            reversed_face = face.Orientation() == TopAbs_REVERSED
            for tri_index in range(1, triangulation.NbTriangles() + 1):
                n1, n2, n3 = triangulation.Triangle(tri_index).Get()
                a = offset + int(n1) - 1
                b = offset + int(n2) - 1
                c = offset + int(n3) - 1
                if reversed_face:
                    b, c = c, b
                triangles.append((a, b, c))
                triangle_topo_ids.append(topo_id)
        return Tessellation(
            vertices=vertices,
            triangles=triangles,
            triangle_topo_ids=triangle_topo_ids,
        )
