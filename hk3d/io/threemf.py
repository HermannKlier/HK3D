# -*- coding: utf-8 -*-
"""Export de 3MF (contenedor ZIP de la 3D Manufacturing Format) (M6: S1).

Escribe un paquete OPC mínimo con las tres entradas obligatorias:

- `[Content_Types].xml` (tipos `rels` y `model`);
- `_rels/.rels` (relación con `/3D/3dmodel.model`);
- `3D/3dmodel.model` (XML con `unit="millimeter"`, un `<object>` con `<mesh>` y
  el `<build>` que lo instancia).

La malla es la teselación del kernel (`hk3d/io/stl.py::tessellate_shape`), de
modo que STL y 3MF comparten geometría y volumen. Unidades: mm.

Depende de: `hk3d/io/stl.py` y `hk3d/kernel/occ.py` (a través de stl).
"""

import zipfile
import xml.etree.ElementTree as ET

from .stl import (
    DEFAULT_ANGULAR_DEFLECTION,
    DEFAULT_DEFLECTION,
    tessellate_shape,
)

__all__ = [
    "CONTENT_TYPES_ENTRY",
    "MODEL_ENTRY",
    "MODEL_NAMESPACE",
    "RELS_ENTRY",
    "export_3mf",
    "model_xml",
    "write_3mf",
]

MODEL_NAMESPACE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
RELATIONSHIPS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
MODEL_REL_TYPE = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"

#: Entradas obligatorias del contenedor 3MF.
CONTENT_TYPES_ENTRY = "[Content_Types].xml"
RELS_ENTRY = "_rels/.rels"
MODEL_ENTRY = "3D/3dmodel.model"

_CONTENT_TYPES_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="%s">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" '
    'ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    "</Types>\n" % CONTENT_TYPES_NS
)

_RELS_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="%s">'
    '<Relationship Id="rel0" Target="/%s" Type="%s"/>'
    "</Relationships>\n" % (RELATIONSHIPS_NS, MODEL_ENTRY, MODEL_REL_TYPE)
)


def _millimetres(value):
    """Número en mm con hasta 6 decimales, sin ceros finales ni `-0`."""
    text = "%.6f" % float(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        text = "0"
    return text


def _qname(name):
    return "{%s}%s" % (MODEL_NAMESPACE, name)


def model_xml(vertices, triangles, unit="millimeter"):
    """XML del `3D/3dmodel.model` con un objeto que contiene la malla dada."""
    ET.register_namespace("", MODEL_NAMESPACE)
    model = ET.Element(_qname("model"), {"unit": str(unit), "xml:lang": "en-US"})
    resources = ET.SubElement(model, _qname("resources"))
    obj = ET.SubElement(resources, _qname("object"), {"id": "1", "type": "model"})
    mesh = ET.SubElement(obj, _qname("mesh"))

    vertices_node = ET.SubElement(mesh, _qname("vertices"))
    for point in vertices:
        ET.SubElement(
            vertices_node,
            _qname("vertex"),
            {
                "x": _millimetres(point[0]),
                "y": _millimetres(point[1]),
                "z": _millimetres(point[2]),
            },
        )
    triangles_node = ET.SubElement(mesh, _qname("triangles"))
    for i, j, k in triangles:
        ET.SubElement(
            triangles_node,
            _qname("triangle"),
            {"v1": str(int(i)), "v2": str(int(j)), "v3": str(int(k))},
        )

    build = ET.SubElement(model, _qname("build"))
    ET.SubElement(build, _qname("item"), {"objectid": "1"})
    body = ET.tostring(model, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n%s\n' % (body,)


def export_3mf(
    shape,
    path,
    kernel=None,
    deflection=DEFAULT_DEFLECTION,
    angular_deflection=DEFAULT_ANGULAR_DEFLECTION,
    topo=None,
    unit="millimeter",
):
    """Escribe `shape` como 3MF en `path` y devuelve la ruta escrita."""
    target = str(path)
    tessellation = tessellate_shape(
        shape,
        kernel=kernel,
        deflection=deflection,
        angular_deflection=angular_deflection,
        topo=topo,
    )
    payload = model_xml(
        list(tessellation.vertices), list(tessellation.triangles), unit=unit
    )
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(CONTENT_TYPES_ENTRY, _CONTENT_TYPES_XML)
        archive.writestr(RELS_ENTRY, _RELS_XML)
        archive.writestr(MODEL_ENTRY, payload)
    return target


#: Alias de `export_3mf` (nombre alternativo de escritura).
write_3mf = export_3mf
