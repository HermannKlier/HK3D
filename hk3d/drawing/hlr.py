# -*- coding: utf-8 -*-
"""S5 (M6): planos técnicos con HLR de OCCT → SVG/PDF.

Proyecta las aristas visibles y ocultas de un `TopoDS_Shape` con
`HLRBRep_Algo` + `HLRBRep_HLRToShape` de OCCT (en proceso, LGPL con excepción)
y arma un plano con tres vistas ortográficas:

- `front` (FRENTE): dirección (0, -1, 0) — ancho del bbox X, alto Z;
- `top` (PLANTA): dirección (0, 0, 1) — ancho X, fondo Y;
- `side` (PERFIL): dirección (-1, 0, 0) — ancho Y, alto Z.

Cada vista se emite con dos capas separadas (`<g id="<vista>-visible">` y
`<g id="<vista>-hidden">`) para que las aristas ocultas queden en una capa
distinta de las visibles, las tres cotas de la caja envolvente (mm) con su
texto y la escala del plano.

El SVG es XML bien formado; el PDF se escribe sin dependencias externas (PDF
1.4, vectorial, sin compresión) con las mismas vistas que el SVG, marcadas con
un comentario `% HK3D-VIEW <vista>` por vista.

Depende de: OCP (cadquery-ocp), `hk3d/core/errors.py` y
`hk3d/kernel/shapes.py` (`shape_bbox`). Python ≥ 3.9.
"""

import math
from pathlib import Path

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from ..core.errors import Hk3dError
from ..kernel.shapes import shape_bbox

__all__ = [
    "DrawingError",
    "VIEWS",
    "bounding_dimensions",
    "export_drawing",
    "project_edges",
]

#: Lado de la hoja A3 (mm), apaisada.
SHEET_A3 = (420.0, 297.0)
#: Margen de la hoja (mm).
MARGIN_MM = 12.0
#: Separación entre vistas (mm).
GAP_MM = 24.0
#: Distancia de la línea de cota al contorno de la vista (mm).
DIM_OFFSET_MM = 10.0
#: Altura de la banda del cajetín (mm).
TITLE_H_MM = 14.0
#: Escalas estándar de reducción (valor = mm de dibujo por mm real).
STANDARD_SCALES = (1.0, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01)
#: Puntos de muestreo para aristas curvas proyectadas.
_CURVE_SAMPLES = 32

#: Vistas ortográficas: (nombre, etiqueta, dirección de vista, eje X de pantalla).
VIEWS = (
    ("front", "FRENTE", (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    ("top", "PLANTA", (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    ("side", "PERFIL", (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
)

#: Cota que se acota en cada vista: eje del bbox (0=X, 1=Y, 2=Z) y orientación.
_VIEW_DIMENSIONS = {
    "front": (0, "h"),
    "top": (1, "v"),
    "side": (2, "v"),
}


class DrawingError(Hk3dError):
    """El plano no se pudo generar (shape nulo o falla de HLR)."""


# ---------------------------------------------------------------- números --


def _fmt(value, digits=3):
    """Número sin ceros sobrantes para SVG/PDF."""
    text = ("%." + str(int(digits)) + "f") % float(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _fmt_dim(value):
    """Texto de cota en mm: 254 -> '254', 25.4 -> '25.4'."""
    text = "%.2f" % float(value)
    text = text.rstrip("0").rstrip(".")
    return text or "0"


def _esc(text):
    """Escapa texto para XML/SVG."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ------------------------------------------------------------------- HLR ---


def _shape_polylines(compound):
    """Polilíneas 2D `[(x, y), ...]` de las aristas del compuesto HLR."""
    if compound is None:
        return []
    try:
        if compound.IsNull():
            return []
    except Exception:
        return []
    polylines = []
    explorer = TopExp_Explorer(compound, TopAbs_EDGE)
    while explorer.More():
        edge = TopoDS.Edge(explorer.Current())
        explorer.Next()
        try:
            curve = BRepAdaptor_Curve(edge)
            first = float(curve.FirstParameter())
            last = float(curve.LastParameter())
            if curve.GetType().name == "GeomAbs_Line":
                params = (first, last)
            else:
                params = [
                    first + (last - first) * i / float(_CURVE_SAMPLES)
                    for i in range(_CURVE_SAMPLES + 1)
                ]
            points = []
            for param in params:
                point = curve.Value(param)
                xy = (float(point.X()), float(point.Y()))
                if not points or (
                    abs(points[-1][0] - xy[0]) > 1e-9 or abs(points[-1][1] - xy[1]) > 1e-9
                ):
                    points.append(xy)
        except Exception:
            continue
        if len(points) >= 2:
            polylines.append(points)
    polylines.sort(key=lambda pl: (round(pl[0][0], 6), round(pl[0][1], 6), len(pl)))
    return polylines


def project_edges(shape, direction, x_direction=(1.0, 0.0, 0.0), origin=(0.0, 0.0, 0.0)):
    """Proyecta `shape` con HLR y devuelve `{"visible": [...], "hidden": [...]}`.

    Cada elemento es una polilínea 2D `[(x, y), ...]` en coordenadas de la vista
    (mm). `direction`: hacia dónde mira la cámara; `x_direction`: eje X de
    pantalla; `origin`: origen del plano de proyección.
    """
    if shape is None:
        raise DrawingError("shape nulo: no se puede proyectar con HLR")
    axis = gp_Ax2(
        gp_Pnt(float(origin[0]), float(origin[1]), float(origin[2])),
        gp_Dir(float(direction[0]), float(direction[1]), float(direction[2])),
        gp_Dir(float(x_direction[0]), float(x_direction[1]), float(x_direction[2])),
    )
    try:
        algo = HLRBRep_Algo()
        algo.Add(shape)
        algo.Projector(HLRAlgo_Projector(axis))
        algo.Update()
        algo.Hide()
        hlr = HLRBRep_HLRToShape(algo)
        visible = _shape_polylines(hlr.VCompound())
        visible.extend(_shape_polylines(hlr.OutLineVCompound()))
        hidden = _shape_polylines(hlr.HCompound())
        hidden.extend(_shape_polylines(hlr.OutLineHCompound()))
    except DrawingError:
        raise
    except Exception as exc:
        raise DrawingError("HLRBRep_Algo falló: %s" % (exc,))
    return {"visible": visible, "hidden": hidden}


def bounding_dimensions(shape):
    """Dimensiones (dx, dy, dz) de la caja envolvente del shape, en mm."""
    if shape is None:
        raise DrawingError("shape nulo: no tiene caja envolvente")
    xmin, ymin, zmin, xmax, ymax, zmax = shape_bbox(shape)
    return (xmax - xmin, ymax - ymin, zmax - zmin)


# ------------------------------------------------------------------ vistas --


def _polyline_bounds(polylines):
    """(min_x, min_y, max_x, max_y) de una lista de polilíneas."""
    xs = [p[0] for pl in polylines for p in pl]
    ys = [p[1] for pl in polylines for p in pl]
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _collect_views(shape):
    """Proyecta las tres vistas y devuelve sus datos en coordenadas de modelo."""
    datos = []
    for name, label, direction, x_direction in VIEWS:
        proyeccion = project_edges(shape, direction, x_direction)
        # el tamaño de la vista sale de las aristas visibles si existen
        base = proyeccion["visible"] or proyeccion["hidden"]
        min_x, min_y, max_x, max_y = _polyline_bounds(base)
        datos.append(
            {
                "name": name,
                "label": label,
                "visible": proyeccion["visible"],
                "hidden": proyeccion["hidden"],
                "min": (min_x, min_y),
                "max": (max_x, max_y),
                "width": max_x - min_x,
                "height": max_y - min_y,
            }
        )
    return datos


def _choose_scale(vistas):
    """Elige la mayor escala estándar que entra en A3 con cotas y cajetín."""
    ancho_vista = {
        v["name"]: v["width"] for v in vistas
    }
    alto_vista = {v["name"]: v["height"] for v in vistas}
    necesita_w = (
        ancho_vista["front"]
        + GAP_MM / 1.0
        + ancho_vista["side"]
        + DIM_OFFSET_MM
    )
    necesita_h = alto_vista["top"] + GAP_MM + alto_vista["front"] + DIM_OFFSET_MM
    disponible_w = SHEET_A3[0] - 2.0 * MARGIN_MM - DIM_OFFSET_MM
    disponible_h = SHEET_A3[1] - 2.0 * MARGIN_MM - TITLE_H_MM - DIM_OFFSET_MM
    for escala in STANDARD_SCALES:
        if (
            necesita_w * escala <= disponible_w + 1e-6
            and necesita_h * escala <= disponible_h + 1e-6
        ):
            return escala
    return STANDARD_SCALES[-1]


def _layout(vistas, scale):
    """Ubica las vistas en la hoja (coordenadas de hoja, mm) y calcula la hoja."""
    por_nombre = {v["name"]: v for v in vistas}
    front = por_nombre["front"]
    top = por_nombre["top"]
    side = por_nombre["side"]

    width = {v["name"]: v["width"] * scale for v in vistas}
    height = {v["name"]: v["height"] * scale for v in vistas}

    x_front = MARGIN_MM + DIM_OFFSET_MM
    y_top = MARGIN_MM
    y_front = y_top + height["top"] + GAP_MM + DIM_OFFSET_MM * 0.5
    x_side = x_front + width["front"] + GAP_MM

    origen = {
        "top": (x_front, y_top),
        "front": (x_front, y_front),
        "side": (x_side, y_front),
    }
    contenido_w = x_side + width["side"] + DIM_OFFSET_MM + 8.0
    contenido_h = y_front + height["front"] + DIM_OFFSET_MM + 8.0
    hoja_w = max(SHEET_A3[0], math.ceil(contenido_w + MARGIN_MM))
    hoja_h = max(SHEET_A3[1], math.ceil(contenido_h + MARGIN_MM + TITLE_H_MM))
    # si no entra en A3, la hoja crece y las vistas quedan donde están
    for vista in vistas:
        vista["origin"] = origen[vista["name"]]
        vista["scaled_width"] = width[vista["name"]]
        vista["scaled_height"] = height[vista["name"]]
    return (hoja_w, hoja_h)


def _to_sheet(vista, point, scale):
    """Punto proyectado (mm de modelo) → coordenadas de hoja (y hacia abajo)."""
    x0, y0 = vista["origin"]
    min_x, min_y = vista["min"]
    max_y = vista["max"][1]
    px = (point[0] - min_x) * scale
    py = (max_y - point[1]) * scale
    return (x0 + px, y0 + py)


def _svg_path(polylines, vista, scale):
    """Atributo `d` de un `<path>` con todas las polilíneas."""
    partes = []
    for polilinea in polylines:
        coordenadas = [_to_sheet(vista, punto, scale) for punto in polilinea]
        if len(coordenadas) < 2:
            continue
        tramo = "M %s %s" % (_fmt(coordenadas[0][0]), _fmt(coordenadas[0][1]))
        for x, y in coordenadas[1:]:
            tramo += " L %s %s" % (_fmt(x), _fmt(y))
        partes.append(tramo)
    return " ".join(partes)


# ------------------------------------------------------------- dimensiones --


def _dimension_specs(vistas, scale, dims):
    """Líneas y textos de las tres cotas de la caja envolvente.

    Devuelve una lista de dicts: `{"view", "value", "text", "line", "ticks",
    "text_pos", "anchor"}` en coordenadas de hoja.
    """
    specs = []
    for vista in vistas:
        eje, orientacion = _VIEW_DIMENSIONS[vista["name"]]
        value = float(dims[eje])
        x0, y0 = vista["origin"]
        w = vista["scaled_width"]
        h = vista["scaled_height"]
        if orientacion == "h":
            y_dim = y0 + h + DIM_OFFSET_MM
            linea = ((x0, y_dim), (x0 + w, y_dim))
            ticks = (
                ((x0, y0 + h), (x0, y_dim + 1.5)),
                ((x0 + w, y0 + h), (x0 + w, y_dim + 1.5)),
            )
            text_pos = (x0 + w / 2.0, y_dim + 3.5)
            anchor = "middle"
        else:
            x_dim = x0 + w + DIM_OFFSET_MM
            linea = ((x_dim, y0), (x_dim, y0 + h))
            ticks = (
                ((x0 + w, y0), (x_dim + 1.5, y0)),
                ((x0 + w, y0 + h), (x_dim + 1.5, y0 + h)),
            )
            text_pos = (x_dim + 2.0, y0 + h / 2.0)
            anchor = "start"
        specs.append(
            {
                "view": vista["name"],
                "value": value,
                "text": "%s mm" % _fmt_dim(value),
                "line": linea,
                "ticks": ticks,
                "text_pos": text_pos,
                "anchor": anchor,
            }
        )
    return specs


def _scale_label(scale):
    """Etiqueta legible de la escala ('Escala 1:1', 'Escala 1:2', ...)."""
    if 1.0 >= scale > 0.0:
        denominador = 1.0 / scale
        if abs(denominador - round(denominador)) < 1e-6:
            return "Escala 1:%d" % int(round(denominador))
        return "Escala 1:%s" % _fmt(denominador, 2)
    return "Escala %s:1" % _fmt(scale, 2)


# --------------------------------------------------------------------- SVG --


def _svg_text(sheet, vistas, specs, title, scale_label):
    """Documento SVG completo (XML bien formado)."""
    hoja_w, hoja_h = sheet
    lineas = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        'width="%smm" height="%smm" viewBox="0 0 %s %s">'
        % (_fmt(hoja_w), _fmt(hoja_h), _fmt(hoja_w), _fmt(hoja_h)),
        "  <title>%s</title>" % _esc(title),
        '  <rect class="sheet" x="0" y="0" width="%s" height="%s" '
        'fill="white" stroke="black" stroke-width="0.5"/>'
        % (_fmt(hoja_w), _fmt(hoja_h)),
    ]
    for vista in vistas:
        nombre = vista["name"]
        x0, y0 = vista["origin"]
        lineas.append(
            '  <g class="view" id="view-%s" data-view="%s" data-width="%s" '
            'data-height="%s">'
            % (nombre, nombre, _fmt(vista["width"]), _fmt(vista["height"]))
        )
        lineas.append(
            '    <g class="layer visible" id="%s-visible" stroke="black" '
            'stroke-width="0.35" fill="none">' % nombre
        )
        d_visible = vista["d_visible"]
        if d_visible:
            lineas.append('      <path d="%s"/>' % d_visible)
        lineas.append("    </g>")
        lineas.append(
            '    <g class="layer hidden" id="%s-hidden" stroke="black" '
            'stroke-width="0.25" fill="none" stroke-dasharray="2 1">' % nombre
        )
        d_hidden = vista["d_hidden"]
        if d_hidden:
            lineas.append('      <path d="%s"/>' % d_hidden)
        lineas.append("    </g>")
        lineas.append(
            '    <text class="view-label" x="%s" y="%s" font-family="Helvetica" '
            'font-size="3.2" text-anchor="middle" fill="black">%s</text>'
            % (_fmt(x0 + vista["scaled_width"] / 2.0), _fmt(y0 - 2.0), _esc(vista["label"]))
        )
        lineas.append("  </g>")

    lineas.append('  <g class="dimensions" stroke="black" stroke-width="0.2" fill="black">')
    for spec in specs:
        (x1, y1), (x2, y2) = spec["line"]
        lineas.append(
            '    <line class="dim-line" x1="%s" y1="%s" x2="%s" y2="%s"/>'
            % (_fmt(x1), _fmt(y1), _fmt(x2), _fmt(y2))
        )
        for (tx1, ty1), (tx2, ty2) in spec["ticks"]:
            lineas.append(
                '    <line class="dim-tick" x1="%s" y1="%s" x2="%s" y2="%s"/>'
                % (_fmt(tx1), _fmt(ty1), _fmt(tx2), _fmt(ty2))
            )
    for spec in specs:
        tx, ty = spec["text_pos"]
        lineas.append(
            '    <text class="dimension" data-view="%s" data-value="%s" x="%s" y="%s" '
            'font-family="Helvetica" font-size="3.0" text-anchor="%s" '
            'fill="black" stroke="none">%s</text>'
            % (
                _esc(spec["view"]),
                _fmt(spec["value"]),
                _fmt(tx),
                _fmt(ty),
                spec["anchor"],
                _esc(spec["text"]),
            )
        )
    lineas.append("  </g>")

    y_titulo = hoja_h - MARGIN_MM + 2.0
    lineas.append(
        '  <g class="title-block" fill="black" font-family="Helvetica">'
    )
    lineas.append(
        '    <text class="title" x="%s" y="%s" font-size="4.5">%s</text>'
        % (_fmt(MARGIN_MM), _fmt(y_titulo), _esc(title))
    )
    lineas.append(
        '    <text class="scale" x="%s" y="%s" font-size="3.5">%s</text>'
        % (_fmt(MARGIN_MM + 120.0), _fmt(y_titulo), _esc(scale_label))
    )
    lineas.append("  </g>")
    lineas.append("</svg>")
    return "\n".join(lineas) + "\n"


# --------------------------------------------------------------------- PDF --


def _pdf_text_escape(text):
    """Escapa texto para una cadena literal PDF."""
    return str(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_document(stream_text, width_pt, height_pt):
    """PDF 1.4 mínimo (una página, sin compresión) con el stream dado."""
    stream_bytes = stream_text.encode("utf-8")
    objetos = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %s %s] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>"
        % (_fmt(width_pt, 2), _fmt(height_pt, 2)),
        "<< /Length %d >>\nstream\n%s\nendstream" % (len(stream_bytes), stream_text),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    salida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for indice, cuerpo in enumerate(objetos, start=1):
        offsets.append(len(salida))
        salida += ("%d 0 obj\n%s\nendobj\n" % (indice, cuerpo)).encode("utf-8")
    inicio_xref = len(salida)
    salida += ("xref\n0 %d\n" % (len(objetos) + 1)).encode("ascii")
    salida += b"0000000000 65535 f \n"
    for offset in offsets:
        salida += ("%010d 00000 n \n" % offset).encode("ascii")
    salida += (
        "trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objetos) + 1, inicio_xref)
    ).encode("ascii")
    return bytes(salida)


def _pdf_bytes(sheet, vistas, specs, title, scale_label):
    """Bytes del PDF con las mismas vistas, capas y cotas que el SVG."""
    factor = 72.0 / 25.4
    hoja_w, hoja_h = sheet
    ancho_pt = hoja_w * factor
    alto_pt = hoja_h * factor

    def pt(x_mm, y_mm):
        return (x_mm * factor, alto_pt - y_mm * factor)

    lineas = [
        # fondo blanco de la hoja y trazo negro
        "1 1 1 rg 0 0 %s %s re f 0 0 0 rg" % (_fmt(ancho_pt, 2), _fmt(alto_pt, 2)),
        "0 J 0 j 0.35 w 0 0 0 RG 0 0 0 rg",
    ]

    def trazo(polylines, vista, scale, dash=None):
        for polilinea in polylines:
            puntos = [_to_sheet(vista, punto, scale) for punto in polilinea]
            if len(puntos) < 2:
                continue
            partes = []
            for indice, (xm, ym) in enumerate(puntos):
                px, py = pt(xm, ym)
                partes.append(
                    "%s %s %s" % (_fmt(px, 2), _fmt(py, 2), "m" if indice == 0 else "l")
                )
            lineas.append(("[%s] 0 d " % dash if dash else "") + " ".join(partes) + " S")

    for vista in vistas:
        lineas.append("%% HK3D-VIEW %s" % vista["name"])
        trazo(vista["visible"], vista, vista["scale"])
        trazo(vista["hidden"], vista, vista["scale"], dash="2 1")
        lineas.append("[] 0 d")

    for vista in vistas:
        x0, y0 = vista["origin"]
        etiqueta = "%s" % vista["label"]
        px, py = pt(x0 + vista["scaled_width"] / 2.0, y0 - 2.0)
        lineas.append(
            "BT /F1 9 Tf 1 0 0 1 %s %s Tm (%s) Tj ET"
            % (_fmt(px, 2), _fmt(py, 2), _pdf_text_escape(etiqueta))
        )

    lineas.append("0.2 w")
    for spec in specs:
        (x1, y1), (x2, y2) = spec["line"]
        p1, p2 = pt(x1, y1), pt(x2, y2)
        lineas.append(
            "%s %s m %s %s l S"
            % (_fmt(p1[0], 2), _fmt(p1[1], 2), _fmt(p2[0], 2), _fmt(p2[1], 2))
        )
        for (tx1, ty1), (tx2, ty2) in spec["ticks"]:
            q1, q2 = pt(tx1, ty1), pt(tx2, ty2)
            lineas.append(
                "%s %s m %s %s l S"
                % (_fmt(q1[0], 2), _fmt(q1[1], 2), _fmt(q2[0], 2), _fmt(q2[1], 2))
            )
    for spec in specs:
        tx, ty = spec["text_pos"]
        px, py = pt(tx, ty)
        lineas.append(
            "BT /F1 8 Tf 1 0 0 1 %s %s Tm (%s) Tj ET"
            % (_fmt(px, 2), _fmt(py, 2), _pdf_text_escape(spec["text"]))
        )

    x_titulo, y_titulo = pt(MARGIN_MM, hoja_h - MARGIN_MM + 2.0)
    lineas.append(
        "BT /F1 12 Tf 1 0 0 1 %s %s Tm (%s) Tj ET"
        % (_fmt(x_titulo, 2), _fmt(y_titulo, 2), _pdf_text_escape(title))
    )
    x_escala, y_escala = pt(MARGIN_MM + 120.0, hoja_h - MARGIN_MM + 2.0)
    lineas.append(
        "BT /F1 10 Tf 1 0 0 1 %s %s Tm (%s) Tj ET"
        % (_fmt(x_escala, 2), _fmt(y_escala, 2), _pdf_text_escape(scale_label))
    )
    return _pdf_document("\n".join(lineas) + "\n", ancho_pt, alto_pt)


# ------------------------------------------------------------------- API ---


def export_drawing(shape, svg_path, pdf_path=None, title="HK3D - plano tecnico", scale=None):
    """Genera el plano técnico del shape en SVG (y PDF si se pasa `pdf_path`).

    - `scale`: mm de dibujo por mm real; si es `None` se elige la mayor escala
      estándar que entra en A3.
    Devuelve `{"svg": Path, "pdf": Path|None, "views": [nombres], "dimensions":
    (dx, dy, dz), "scale": float}`.
    """
    if shape is None:
        raise DrawingError("shape nulo: no se puede generar el plano")
    svg_path = Path(svg_path)
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    vistas = _collect_views(shape)
    dims = bounding_dimensions(shape)
    escala = float(scale) if scale else _choose_scale(vistas)
    if escala <= 0.0:
        raise DrawingError("escala inválida: %r" % (scale,))
    hoja = _layout(vistas, escala)
    for vista in vistas:
        vista["scale"] = escala
        vista["d_visible"] = _svg_path(vista["visible"], vista, escala)
        vista["d_hidden"] = _svg_path(vista["hidden"], vista, escala)
    specs = _dimension_specs(vistas, escala, dims)
    etiqueta_escala = _scale_label(escala)

    svg_path.write_text(
        _svg_text(hoja, vistas, specs, title, etiqueta_escala), encoding="utf-8"
    )

    pdf_resultado = None
    if pdf_path:
        pdf_path = Path(pdf_path)
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        pdf_path.write_bytes(
            _pdf_bytes(hoja, vistas, specs, title, etiqueta_escala)
        )
        pdf_resultado = pdf_path

    return {
        "svg": svg_path,
        "pdf": pdf_resultado,
        "views": [vista["name"] for vista in vistas],
        "dimensions": dims,
        "scale": escala,
    }
