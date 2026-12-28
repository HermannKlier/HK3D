# -*- coding: utf-8 -*-
"""Export de malla STL binario (M6: S1).

Toma la teselación del kernel (`kernel.tessellate(shape)` → `Tessellation` con
`vertices`, `triangles` y `triangle_topo_ids`) y escribe un STL binario: cabecera
de 80 bytes, contador `uint32` de triángulos y 50 bytes por triángulo (normal y
tres vértices como `float32` little-endian + atributo `uint16`). Los triángulos
se emiten en el orden y con la orientación que entrega el kernel, de modo que la
malla de un sólido cerrado queda cerrada también por posición (vértices
coincidentes soldados) y su volumen por divergencia coincide con el del BRep.

Helpers reutilizados por `hk3d/io/threemf.py`: `tessellate_shape`, `mesh_volume`
y `edge_topology`. Unidades: mm.

Depende de: `hk3d/kernel/shapes.py` (`Tessellation`) y, por defecto,
`hk3d/kernel/occ.py::OccBackend` (import perezoso).
"""

import struct

from ..kernel.shapes import Tessellation

__all__ = [
    "DEFAULT_ANGULAR_DEFLECTION",
    "DEFAULT_DEFLECTION",
    "edge_topology",
    "export_stl",
    "mesh_volume",
    "tessellate_shape",
    "write_stl",
]

#: Tolerancia lineal de teselado por defecto (mm); la del kernel OCCT.
DEFAULT_DEFLECTION = 0.1
#: Tolerancia angular de teselado por defecto (rad).
DEFAULT_ANGULAR_DEFLECTION = 0.1

_HEADER_BYTES = 80
_RECORD = struct.Struct("<12fH")


def _default_kernel():
    """Backend OCCT del kernel (import perezoso para no cargar OCP al importar)."""
    from ..kernel.occ import OccBackend

    return OccBackend()


def tessellate_shape(
    shape,
    kernel=None,
    deflection=DEFAULT_DEFLECTION,
    angular_deflection=DEFAULT_ANGULAR_DEFLECTION,
    topo=None,
):
    """Tesela `shape` con la tolerancia del kernel y devuelve el `Tessellation`.

    Si se pasa `topo` (un `hk3d/core/topo_id.py::TopoId`) los
    `triangle_topo_ids` traen los ids registrados; si no, `"face-<i>"`.
    """
    kernel = kernel or _default_kernel()
    tessellation = kernel.tessellate(
        shape,
        deflection=float(deflection),
        angular_deflection=float(angular_deflection),
        topo=topo,
    )
    if tessellation is None:
        return Tessellation()
    return tessellation


def _triangle_normal(a, b, c):
    """Normal (no unitaria) del triángulo `a`, `b`, `c`."""
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    return (
        uy * vz - uz * vy,
        uz * vx - ux * vz,
        ux * vy - uy * vx,
    )


def mesh_volume(vertices, triangles):
    """Volumen con signo de la malla por divergencia (suma de tetraedros).

    Positivo si los triángulos están orientados hacia afuera. Unidades: mm³.
    """
    total = 0.0
    for i, j, k in triangles:
        a = vertices[int(i)]
        b = vertices[int(j)]
        c = vertices[int(k)]
        total += (
            float(a[0]) * (float(b[1]) * float(c[2]) - float(b[2]) * float(c[1]))
            - float(a[1]) * (float(b[0]) * float(c[2]) - float(b[2]) * float(c[0]))
            + float(a[2]) * (float(b[0]) * float(c[1]) - float(b[1]) * float(c[0]))
        )
    return total / 6.0


def edge_topology(vertices, triangles, digits=4):
    """Topología de aristas de la malla con vértices soldados por posición.

    Devuelve un dict con `vertices` (cantidad de vértices únicos), `edges`
    (aristas no dirigidas), `free_edges` (usadas por 1 triángulo),
    `non_manifold_edges` (usadas por más de 2) y `bad_orientation` (aristas
    dirigidas repetidas, síntoma de orientación inconsistente). Un sólido
    cerrado tiene las cuatro últimas listas vacías excepto `edges`.
    """
    index = {}
    welded = []
    scale = 10.0 ** int(digits)
    for i, j, k in triangles:
        corners = []
        for position in (int(i), int(j), int(k)):
            point = vertices[position]
            key = (
                round(float(point[0]) * scale),
                round(float(point[1]) * scale),
                round(float(point[2]) * scale),
            )
            if key not in index:
                index[key] = len(index)
            corners.append(index[key])
        welded.append(tuple(corners))

    undirected = {}
    directed = {}
    for a, b, c in welded:
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u <= v else (v, u)
            undirected[key] = undirected.get(key, 0) + 1
            directed[(u, v)] = directed.get((u, v), 0) + 1
    return {
        "vertices": len(index),
        "edges": len(undirected),
        "free_edges": sorted(key for key, n in undirected.items() if n == 1),
        "non_manifold_edges": sorted(key for key, n in undirected.items() if n > 2),
        "bad_orientation": sorted(key for key, n in directed.items() if n != 1),
    }


def _encode_triangle(a, b, c):
    """Registro binario de 50 bytes para un triángulo."""
    nx, ny, nz = _triangle_normal(a, b, c)
    length = (nx * nx + ny * ny + nz * nz) ** 0.5
    if length > 0.0:
        nx, ny, nz = nx / length, ny / length, nz / length
    return _RECORD.pack(
        nx, ny, nz,
        a[0], a[1], a[2],
        b[0], b[1], b[2],
        c[0], c[1], c[2],
        0,
    )


def export_stl(
    shape,
    path,
    kernel=None,
    deflection=DEFAULT_DEFLECTION,
    angular_deflection=DEFAULT_ANGULAR_DEFLECTION,
    topo=None,
):
    """Escribe `shape` como STL binario en `path` y devuelve la ruta escrita.

    La malla es la del kernel (`kernel.tessellate`), sin reparaciones: si el
    sólido BRep es cerrado, el STL también lo es por posición de vértices.
    """
    target = str(path)
    tessellation = tessellate_shape(
        shape,
        kernel=kernel,
        deflection=deflection,
        angular_deflection=angular_deflection,
        topo=topo,
    )
    vertices = list(tessellation.vertices)
    triangles = list(tessellation.triangles)
    header = ("HK3D STL binario - mm - %d triangulos" % (len(triangles),)).encode("ascii")
    header = header[:_HEADER_BYTES].ljust(_HEADER_BYTES, b" ")
    chunks = [header, struct.pack("<I", len(triangles))]
    for i, j, k in triangles:
        chunks.append(
            _encode_triangle(vertices[int(i)], vertices[int(j)], vertices[int(k)])
        )
    with open(target, "wb") as handle:
        handle.write(b"".join(chunks))
    return target


#: Alias de `export_stl` (nombre alternativo de escritura).
write_stl = export_stl
