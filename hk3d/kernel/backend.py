# -*- coding: utf-8 -*-
"""Protocolo del backend de kernel (docs/EJECUCION.md, «Interfaces clave»).

Toda implementación concreta (hoy `hk3d/kernel/occ.py` sobre OCP) expone estas
18 operaciones más las de superficie de M12 (`surface_sweep`, `thicken`, `sew`,
`nurbs_surface`). El núcleo (`hk3d/core/`) consume el kernel por duck typing;
este `Protocol` documenta y verifica el contrato.

Convenciones:
- unidades internas: mm y grados;
- toda operación devuelve un shape (`TopoDS_Shape` en el backend OCCT) y lanza
  `KernelError(operation, diagnosis)` si el kernel falla o si la geometría
  resultante no pasa la validación de OCCT;
- `validate(shape)` devuelve `bool`, nunca lanza;
- `tessellate(shape)` devuelve un objeto con `.vertices` (lista de `(x, y, z)`),
  `.triangles` (lista de `(i, j, k)`) y `.triangle_topo_ids` (lista de str
  paralela a `.triangles`).
"""

from typing import Any, Optional, Protocol, Sequence, Tuple, runtime_checkable

from .shapes import BBox, Point, Tessellation

__all__ = ["KernelBackend"]


@runtime_checkable
class KernelBackend(Protocol):
    """Operaciones que todo backend de geometría de HK3D debe exponer."""

    # ------------------------------------------------------------ sólidos --

    def make_box(
        self,
        dx: float,
        dy: float,
        dz: float,
        origin: Sequence[float] = (0.0, 0.0, 0.0),
    ) -> Any:
        """Caja dx x dy x dz con la esquina inferior en `origin` (mm)."""
        ...

    def extrude_profile(
        self,
        profile: Any,
        depth: float,
        direction: Optional[Sequence[float]] = None,
    ) -> Any:
        """Extruye un perfil (shape o lista de puntos (x, y)) una distancia `depth`.

        Sin `direction` se extruye según +Z.
        """
        ...

    def revolve_profile(
        self,
        profile: Any,
        angle_deg: float = 360.0,
        axis_origin: Sequence[float] = (0.0, 0.0, 0.0),
        axis_direction: Sequence[float] = (0.0, 0.0, 1.0),
    ) -> Any:
        """Revoluciona un perfil alrededor de un eje.

        Si el perfil es una lista de puntos, son pares (r, z) en el plano XZ.
        """
        ...

    def fillet(self, shape: Any, edges: Any, radius: float) -> Any:
        """Redondea `edges` (None o vacío = todas las aristas) con `radius`."""
        ...

    def chamfer(self, shape: Any, edges: Any, distance: float) -> Any:
        """Chaflana `edges` (None o vacío = todas las aristas) con `distance`."""
        ...

    def shell(self, shape: Any, thickness: float, faces: Optional[Any] = None) -> Any:
        """Vacía el sólido con pared de espesor `thickness` (mm).

        `faces` son las caras que se eliminan (la abertura); None = ninguna.
        """
        ...

    def boolean(self, kind: str, a: Any, b: Any) -> Any:
        """Operación booleana `kind` en {"fuse", "cut", "common"} entre a y b."""
        ...

    def hole(
        self,
        shape: Any,
        center: Sequence[float],
        axis: Sequence[float],
        diameter: float,
        depth: float,
    ) -> Any:
        """Agujero cilíndrico de `diameter` y `depth` desde `center` según `axis`."""
        ...

    def pattern(
        self,
        shape: Any,
        kind: str,
        count: int,
        spacing: float = 0.0,
        direction: Sequence[float] = (1.0, 0.0, 0.0),
        axis_origin: Sequence[float] = (0.0, 0.0, 0.0),
        axis_direction: Sequence[float] = (0.0, 0.0, 1.0),
        step_angle_deg: float = 0.0,
    ) -> Any:
        """Repite `shape` `count` veces: `kind` en {"linear", "circular"}."""
        ...

    def mirror(
        self,
        shape: Any,
        plane_origin: Sequence[float] = (0.0, 0.0, 0.0),
        plane_normal: Sequence[float] = (1.0, 0.0, 0.0),
    ) -> Any:
        """Copia reflejada de `shape` respecto del plano dado (sin fusionar)."""
        ...

    # ------------------------------------------------------------ consultas -

    # ---------------------------------------------------- superficies (M12) --

    def surface_sweep(self, profile: Any, path_points: Any) -> Any:
        """Lámina abierta que barre un perfil 2D por un camino de puntos 3D."""

    def thicken(self, surface: Any, thickness: float, direction: str = "out") -> Any:
        """Espesor de una lámina o cara → sólido (`direction` en {"out", "in"})."""

    def sew(self, shapes: Any, tolerance: float = 1.0e-3) -> Any:
        """Cose caras o láminas; si el cosido cierra, devuelve un sólido."""

    def nurbs_surface(
        self,
        control_grid: Any,
        degree_u: int,
        degree_v: int,
        weights: Optional[Any] = None,
    ) -> Any:
        """Cara NURBS desde una grilla de puntos de control m×n."""

    # ------------------------------------------------------------ consultas --

    def validate(self, shape: Any) -> bool:
        """True si OCCT considera válida la geometría (nunca lanza)."""
        ...

    def volume(self, shape: Any) -> float:
        """Volumen en mm³ (positivo)."""
        ...

    def area(self, shape: Any) -> float:
        """Área total de las caras en mm²."""
        ...

    def center_of_mass(self, shape: Any) -> Point:
        """Centro de volumen en mm."""
        ...

    def bounding_box(self, shape: Any) -> BBox:
        """Caja envolvente (xmin, ymin, zmin, xmax, ymax, zmax) en mm."""
        ...

    # ------------------------------------------------------------- E/S ------

    def export_step(self, shape: Any, path: Any) -> None:
        """Escribe `shape` como STEP en `path`."""
        ...

    def import_step(self, path: Any) -> Any:
        """Lee un shape desde un archivo STEP."""
        ...

    def tessellate(
        self,
        shape: Any,
        deflection: float = 0.1,
        angular_deflection: float = 0.1,
        topo: Optional[Any] = None,
    ) -> Tessellation:
        """Tesela `shape`.

        Si se pasa `topo` (un `TopoId`), `triangle_topo_ids` usa los ids
        registrados para las caras del shape.
        """
        ...
