# -*- coding: utf-8 -*-
"""Panel de croquis 2D de HK3D (M4: S4).

`SketchPanel` (QWidget) entra en el croquis de una feature `"sketch"` del
documento, agrega entidades (`Point`/`Line`/`Circle`/`Arc`/`Spline`), aplica
las 11 restricciones de M3 (`hk3d/sketch/solver.py::CONSTRAINT_TYPES`) y
muestra el resultado del solver (`converged`, `dof`, `residual_norm`,
`conflicts`).

Contrato de edición (del documento al panel y de vuelta):

- al entrar (`enter_sketch`) el croquis se lee de `feature.params` y queda como
  **copia de trabajo** (`panel.sketch`, un `hk3d/sketch/entities.py::Sketch`);
  las dimensiones de primer nivel de los `params` (p. ej. `"B": "B"`) quedan en
  `panel.dimensions` (`values` para el solver);
- las ediciones (entidades y restricciones) tocan **solo** la copia de trabajo:
  la feature del documento no cambia;
- `solve()` resuelve la copia contra `panel.dimensions` y
  `Document.parameters`. Si converge, escribe `dict(sketch.to_dict(),
  **dimensions)` en `feature.params` y emite `solved`; si **no** converge deja
  la feature intacta, marca el estado de conflicto (`has_conflict`) y emite
  `conflictDetected`. Un croquis sobre-restringido nunca modifica el documento.

Slots Qt (los mismos que dispara el mouse; invocables en modo headless
`QT_QPA_PLATFORM=offscreen`). Firmas exactas:

    enter_sketch(feature_id: str) -> Sketch
    draw_rectangle(x0: float, y0: float, x1: float, y1: float) -> list[str]
    add_point(x: float, y: float, fixed: bool = False) -> str
    add_line(p1: str, p2: str) -> str
    add_circle(center: str, radius: float) -> str
    add_arc(center: str, start: str, end: str) -> str
    add_spline(points: list[str], closed: bool = False) -> str
    add_coincident(p1: str, p2: str) -> str
    add_horizontal(p1: str, p2: str) -> str
    add_vertical(p1: str, p2: str) -> str
    add_distance(p1: str, p2: str, value: object) -> str
    add_parallel(e1: str, e2: str) -> str
    add_perpendicular(e1: str, e2: str) -> str
    add_tangent(e1: str, e2: str) -> str
    add_angle(e1: str, e2: str, value: object) -> str
    add_radius(entity: str, value: object) -> str
    add_equal(e1: str, e2: str) -> str
    add_symmetric(p1: str, p2: str, axis: str) -> str
    add_constraint(spec: dict) -> str
    set_tool(name: str) -> str
    solve() -> SolveResult

`add_*` devuelve el id generado (`p<N>`, `L<N>`/`K<N>`/`A<N>`/`S<N>`, `c<N>`),
con la misma numeración que el croquis de la viga de
`examples/viga_parametrica.py::beam_sketch` (`p0..p7`, `L1..L4`, `c1..c10`).

`value` acepta número, el nombre de una dimensión del croquis (`"B"`) o una
expresión de `hk3d/core/parameters.py`; si el texto es un identificador que
existe en `Document.parameters` se registra como dimensión de primer nivel de la
feature con el mismo nombre, igual que `beam_sketch` (`B="B"`, `H="H"`).

`SketchPanel` también expone el estado del solver: propiedades `converged`,
`has_conflict`, `dof`, `residual_norm`, `conflicts`, y los métodos
`sketch_params()`, `solver_report()` (dict serializable), `status_text()`
(español, para la barra de estado) y `display_points()` (geometría resuelta si el
último `solve()` convergió).

El mouse del lienzo (`panel.canvas`, un `_SketchCanvas`) emite
`pointClicked(x, y)` en coordenadas del croquis y el panel lo despacha a los
slots públicos según la herramienta activa (`TOOLS`: rectángulo de dos clics;
coincidencia/horizontal/vertical/distancia de dos puntos; la distancia toma el
valor de `distance_spin`). `panel.canvas.world_to_pixel(x, y)` y
`pixel_to_world(px, py)` permiten manejar el mismo camino en tests headless.

Depende de: hk3d/sketch/{entities,solver}.py, hk3d/core/{errors,model}.py y
PySide6 (`QtCore`, `QtGui`, `QtWidgets`).
"""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.errors import Hk3dError
from ..sketch.entities import Arc, Circle, Line, Point, Sketch, Spline, arc_points
from ..sketch.solver import CONSTRAINT_TYPES, SolveResult, solve

__all__ = [
    "DEFAULT_DISTANCE_MM",
    "DEFAULT_FILLET_RADIUS_MM",
    "POINT_PICK_PX",
    "RECTANGLE_EDGES",
    "RECTANGLE_OFFSETS",
    "SketchPanel",
    "TOOL_GROUPS",
    "TOOL_LABELS",
    "TOOLS",
    "tool_icon",
]

#: Herramientas del mouse del lienzo (en el orden del selector de la UI).
TOOLS = (
    "select",
    "rectangle",
    "rect3",
    "line",
    "polyline",
    "circle",
    "arc",
    "point",
    "polygon",
    "slot",
    "spline",
    "ellipse",
    "trim",
    "offset",
    "mirror",
    "fillet",
    "coincident",
    "horizontal",
    "vertical",
    "distance",
    "dimension",
)
#: Etiqueta en español de cada herramienta (UI en español, identificadores en inglés).
TOOL_LABELS = {
    "select": "Seleccionar",
    "rectangle": "Rectángulo",
    "rect3": "Rectángulo 3 puntos",
    "line": "Línea",
    "polyline": "Polilínea",
    "circle": "Círculo",
    "arc": "Arco",
    "point": "Punto",
    "polygon": "Polígono",
    "slot": "Ranura",
    "spline": "Spline",
    "ellipse": "Elipse",
    "trim": "Recortar",
    "offset": "Desfase",
    "mirror": "Espejo",
    "fillet": "Redondeo",
    "coincident": "Coincidencia",
    "horizontal": "Horizontal",
    "vertical": "Vertical",
    "distance": "Distancia",
    "dimension": "Cota",
}
#: Grupos de la barra de herramientas del croquis (M13, S1): cada grupo es una
#: fila de botones con icono; la unión de los grupos es exactamente `TOOLS`.
TOOL_GROUPS = {
    "crear": (
        "select", "line", "polyline", "rectangle", "rect3", "circle", "arc",
        "polygon", "slot", "spline", "ellipse", "point",
    ),
    "modificar": ("trim", "offset", "mirror", "fillet"),
    "restricciones": ("coincident", "horizontal", "vertical", "distance", "dimension"),
}
#: Título en español de cada grupo de la barra.
GROUP_LABELS = {
    "crear": "Crear",
    "modificar": "Modificar",
    "restricciones": "Restricciones",
}
#: Radio inicial de la herramienta de redondeo (mm).
DEFAULT_FILLET_RADIUS_MM = 5.0
#: Radio (px) para seleccionar un punto del croquis con el mouse.
POINT_PICK_PX = 12.0
#: Valor inicial de la herramienta de distancia con el mouse (mm).
DEFAULT_DISTANCE_MM = 25.4

#: Claves de `Feature.params` que pertenecen al croquis (el resto son dimensiones).
_SKETCH_KEYS = ("plane", "points", "entities", "constraints")

#: Plantilla del rectángulo: `((esquina_x, esquina_y), (dx, dy))` por punto.
#: Cada arista se dibuja con sus dos extremos propios (8 puntos) y los extremos
#: quedan a propósito desalineados alrededor de la esquina (`dx`, `dy` en mm),
#: de modo que el croquis se cierra recién con las restricciones de coincidencia,
#: horizontal/vertical y distancia. Con el rectángulo `(0, 0)-(25.4, 25.4)`
#: reproduce exactamente los puntos de `examples/viga_parametrica.py::beam_sketch`
#: (`p0..p7`). `(esquina_x, esquina_y)` usa 0 = inicio del arrastre y 1 = fin.
RECTANGLE_OFFSETS = (
    ((0.0, 0.0), (0.0, 0.0)),   # p0: esquina inicial (punto fijo)
    ((1.0, 0.0), (0.4, 0.5)),   # p1: extremo libre de la arista inferior
    ((1.0, 0.0), (0.6, -0.4)),  # p2: extremo inicial de la arista derecha
    ((1.0, 1.0), (0.3, 0.4)),   # p3: extremo final de la arista derecha
    ((1.0, 1.0), (-0.4, 0.5)),  # p4: extremo inicial de la arista superior
    ((0.0, 1.0), (-0.3, 0.6)),  # p5: extremo libre de la arista superior
    ((0.0, 1.0), (0.4, -0.5)),  # p6: extremo inicial de la arista izquierda
    ((0.0, 0.0), (-0.5, 0.3)),  # p7: extremo final de la arista izquierda
)
#: Aristas del rectángulo como pares de índices en `RECTANGLE_OFFSETS`.
RECTANGLE_EDGES = ((0, 1), (2, 3), (4, 5), (6, 7))


# ------------------------------------------------------------- iconos ------


def _iconos_croquis():
    """Tabla `nombre -> dibujante(painter)` con los iconos vectoriales (24x24)."""
    trazo = QtGui.QPainterPath

    def _pluma_arco(painter, rect, inicio, extension):
        painter.drawArc(rect, inicio, extension)

    def select(painter):
        camino = trazo()
        camino.moveTo(7, 4)
        camino.lineTo(7, 19)
        camino.lineTo(11, 15)
        camino.lineTo(14, 20)
        camino.lineTo(16, 19)
        camino.lineTo(13, 14)
        camino.lineTo(18, 14)
        camino.closeSubpath()
        painter.drawPath(camino)

    def line(painter):
        painter.drawLine(4, 20, 20, 4)
        painter.setBrush(painter.pen().color())
        painter.drawEllipse(QtCore.QPointF(4, 20), 1.6, 1.6)
        painter.drawEllipse(QtCore.QPointF(20, 4), 1.6, 1.6)
        painter.setBrush(QtCore.Qt.NoBrush)

    def polyline(painter):
        camino = trazo()
        camino.moveTo(3, 18)
        camino.lineTo(9, 7)
        camino.lineTo(15, 15)
        camino.lineTo(21, 5)
        painter.drawPath(camino)

    def rectangle(painter):
        painter.drawRect(4, 6, 16, 12)

    def rect3(painter):
        painter.drawRect(5, 7, 14, 10)
        painter.setBrush(painter.pen().color())
        for x, y in ((5, 7), (19, 7), (19, 17)):
            painter.drawEllipse(QtCore.QPointF(x, y), 1.4, 1.4)
        painter.setBrush(QtCore.Qt.NoBrush)

    def circle(painter):
        painter.drawEllipse(QtCore.QPointF(12, 12), 8.0, 8.0)
        painter.drawEllipse(QtCore.QPointF(12, 12), 1.2, 1.2)

    def arc(painter):
        _pluma_arco(painter, QtCore.QRectF(4, 6, 16, 16), 0, 180 * 16)
        painter.drawEllipse(QtCore.QPointF(20, 14), 1.4, 1.4)

    def polygon(painter):
        camino = trazo()
        for indice in range(6):
            angulo = math.radians(60 * indice - 90)
            x = 12 + 8 * math.cos(angulo)
            y = 12 + 8 * math.sin(angulo)
            if indice == 0:
                camino.moveTo(x, y)
            else:
                camino.lineTo(x, y)
        camino.closeSubpath()
        painter.drawPath(camino)

    def slot(painter):
        painter.drawRoundedRect(QtCore.QRectF(3, 8, 18, 8), 4, 4)

    def spline(painter):
        camino = trazo()
        camino.moveTo(3, 17)
        camino.cubicTo(8, 4, 14, 20, 21, 6)
        painter.drawPath(camino)

    def ellipse(painter):
        painter.drawEllipse(QtCore.QPointF(12, 12), 9.0, 6.0)

    def point(painter):
        painter.setBrush(painter.pen().color())
        painter.drawEllipse(QtCore.QPointF(12, 12), 3.0, 3.0)
        painter.setBrush(QtCore.Qt.NoBrush)

    def trim(painter):
        painter.drawLine(4, 18, 11, 8)
        painter.drawLine(13, 7, 20, 18)
        painter.drawLine(9, 20, 15, 20)

    def offset(painter):
        camino = trazo()
        camino.moveTo(4, 6)
        camino.cubicTo(10, 2, 14, 22, 20, 18)
        painter.drawPath(camino)
        camino2 = trazo()
        camino2.moveTo(4, 11)
        camino2.cubicTo(9, 8, 13, 24, 19, 21)
        painter.drawPath(camino2)

    def mirror(painter):
        pluma = QtGui.QPen(painter.pen())
        pluma.setStyle(QtCore.Qt.DashLine)
        painter.setPen(pluma)
        painter.drawLine(12, 3, 12, 21)
        painter.setPen(QtGui.QPen(pluma.color(), pluma.widthF(), QtCore.Qt.SolidLine))
        painter.drawLine(10, 12, 4, 6)
        painter.drawLine(10, 12, 4, 18)
        painter.drawLine(14, 12, 20, 6)
        painter.drawLine(14, 12, 20, 18)

    def fillet(painter):
        camino = trazo()
        camino.moveTo(4, 20)
        camino.lineTo(4, 11)
        camino.quadTo(4, 4, 11, 4)
        camino.lineTo(20, 4)
        painter.drawPath(camino)
        painter.drawEllipse(QtCore.QPointF(8, 8), 1.4, 1.4)

    def coincident(painter):
        painter.drawLine(5, 18, 19, 6)
        painter.setBrush(painter.pen().color())
        painter.drawEllipse(QtCore.QPointF(12, 12), 2.2, 2.2)
        painter.setBrush(QtCore.Qt.NoBrush)

    def horizontal(painter):
        painter.drawLine(4, 12, 20, 12)
        painter.drawLine(7, 9, 4, 12)
        painter.drawLine(7, 15, 4, 12)
        painter.drawLine(17, 9, 20, 12)
        painter.drawLine(17, 15, 20, 12)

    def vertical(painter):
        painter.drawLine(12, 4, 12, 20)
        painter.drawLine(9, 7, 12, 4)
        painter.drawLine(15, 7, 12, 4)
        painter.drawLine(9, 17, 12, 20)
        painter.drawLine(15, 17, 12, 20)

    def distance(painter):
        painter.drawLine(5, 5, 5, 19)
        painter.drawLine(19, 5, 19, 19)
        painter.drawLine(7, 12, 17, 12)
        painter.drawLine(7, 12, 10, 9)
        painter.drawLine(7, 12, 10, 15)
        painter.drawLine(17, 12, 14, 9)
        painter.drawLine(17, 12, 14, 15)

    def delete(painter):
        painter.drawLine(5, 7, 19, 7)
        painter.drawLine(9, 7, 10, 4)
        painter.drawLine(15, 7, 14, 4)
        camino = trazo()
        camino.moveTo(7, 7)
        camino.lineTo(8, 20)
        camino.lineTo(16, 20)
        camino.lineTo(17, 7)
        painter.drawPath(camino)
        painter.drawLine(10, 10, 10, 17)
        painter.drawLine(14, 10, 14, 17)

    def dimension(painter):
        painter.drawLine(5, 19, 19, 5)
        painter.drawLine(5, 19, 5, 13)
        painter.drawLine(19, 5, 19, 11)
        painter.drawLine(12, 12, 8, 12)
        painter.drawLine(12, 12, 16, 12)

    return {
        "select": select,
        "line": line,
        "polyline": polyline,
        "rectangle": rectangle,
        "rect3": rect3,
        "circle": circle,
        "arc": arc,
        "polygon": polygon,
        "slot": slot,
        "spline": spline,
        "ellipse": ellipse,
        "point": point,
        "trim": trim,
        "offset": offset,
        "mirror": mirror,
        "fillet": fillet,
        "coincident": coincident,
        "horizontal": horizontal,
        "vertical": vertical,
        "distance": distance,
        "dimension": dimension,
        "delete": delete,
    }


_ICONOS_CROQUIS = _iconos_croquis()


def tool_icon(nombre, size=24):
    """Icono vectorial `QIcon` de una herramienta del croquis (nunca nulo)."""
    escala = 2
    pixmap = QtGui.QPixmap(int(size) * escala, int(size) * escala)
    pixmap.setDevicePixelRatio(escala)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    try:
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        pluma = QtGui.QPen(QtGui.QColor("#1f2933"), 1.6)
        pluma.setCapStyle(QtCore.Qt.RoundCap)
        pluma.setJoinStyle(QtCore.Qt.RoundJoin)
        painter.setPen(pluma)
        dibujante = _ICONOS_CROQUIS.get(str(nombre))
        if dibujante is not None:
            dibujante(painter)
    finally:
        painter.end()
    return QtGui.QIcon(pixmap)


# ------------------------------------------------------------- utilidades ---


def _next_id(existing, prefix, start=1):
    """Siguiente id libre con `prefix` + número (`start` como primer valor)."""
    highest = start - 1
    for identifier in existing:
        text = str(identifier or "")
        if text.startswith(prefix) and text[len(prefix):].isdigit():
            highest = max(highest, int(text[len(prefix):]))
    return "%s%d" % (prefix, highest + 1)


def _sketch_dimensions(params):
    """Dimensiones de primer nivel de `Feature.params` (todo lo que no es croquis)."""
    out = {}
    for name, value in (params or {}).items():
        if str(name) in _SKETCH_KEYS:
            continue
        out[str(name)] = value
    return out


def _corner(use_end_x, use_end_y, x0, y0, x1, y1):
    """Esquina del rectángulo: 0 usa el inicio del arrastre y 1 el fin."""
    return (float(x1) if use_end_x else float(x0), float(y1) if use_end_y else float(y0))


def _interseccion_parametro(ax, ay, adx, ady, bx, by, bdx, bdy):
    """Parámetro `t` en [0, 1] donde A + t·ad corta a B + s·bd (o None)."""
    det = -adx * bdy + bdx * ady
    if abs(det) < 1e-12:
        return None
    dx0, dy0 = bx - ax, by - ay
    t = (-dx0 * bdy + bdx * dy0) / det
    s = (adx * dy0 - ady * dx0) / det
    if -1e-12 <= t <= 1.0 + 1e-12 and -1e-12 <= s <= 1.0 + 1e-12:
        return max(0.0, min(1.0, t))
    return None


def _point_refs(spec):
    refs = []
    points = spec.get("points")
    if isinstance(points, (list, tuple)):
        refs.extend(str(pid) for pid in points)
    if spec.get("point") is not None:
        refs.append(str(spec["point"]))
    return refs


def _entity_refs(spec):
    refs = []
    entities = spec.get("entities")
    if isinstance(entities, (list, tuple)):
        refs.extend(str(eid) for eid in entities)
    elif isinstance(entities, str) and entities:
        refs.append(entities)
    for key in ("entity", "axis"):
        if spec.get(key) is not None:
            refs.append(str(spec[key]))
    return refs


# ------------------------------------------------------------- lienzo 2D ---


class _SketchCanvas(QtWidgets.QWidget):
    """Lienzo 2D del croquis: dibuja la geometría y traduce el clic a mm.

    Mantiene la vista ajustada a la caja del croquis con un margen del 10 % y
    emite `pointClicked(x, y)` con coordenadas del croquis (mm, y hacia arriba).
    No abre ventana ni usa GPU: se dibuja con `QPainter`, así que funciona con
    `QT_QPA_PLATFORM=offscreen`.
    """

    #: Emitida con las coordenadas del croquis (mm) donde se hizo clic.
    pointClicked = QtCore.Signal(float, float)
    #: Doble clic: cierra la polilínea en curso.
    doubleClicked = QtCore.Signal()
    #: Movimiento del mouse sobre el lienzo (preview en vivo).
    pointHovered = QtCore.Signal(float, float)

    def __init__(self, panel, parent=None):
        super().__init__(parent)
        self._panel = panel
        self._drag = None
        self.setMinimumSize(160, 120)
        self.setAutoFillBackground(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.resize(320, 240)

    # ---------------------------------------------------------- vista ----

    #: Extensión mínima de la vista (mm): evita que la escala explote cuando
    #: el croquis tiene uno o dos puntos casi coincidentes.
    SPAN_MINIMO_MM = 100.0

    def bounds(self):
        """Caja de la vista `(xmin, ymin, xmax, ymax)` en mm, estable.

        Se centra en el croquis pero nunca baja de `SPAN_MINIMO_MM` de lado: así
        el mapeo píxel → mm no se dispara al empezar a dibujar.
        """
        minimo = float(self.SPAN_MINIMO_MM)
        points = self._panel.display_points()
        if not points:
            mitad = minimo / 2.0
            return (-mitad, -mitad, mitad, mitad)
        xs = [float(position[0]) for position in points.values()]
        ys = [float(position[1]) for position in points.values()]
        xmin, xmax = min(xs), max(xs)
        ymin, ymax = min(ys), max(ys)
        extension = max(xmax - xmin, ymax - ymin, minimo)
        centro_x = 0.5 * (xmin + xmax)
        centro_y = 0.5 * (ymin + ymax)
        mitad = extension / 2.0
        return (centro_x - mitad, centro_y - mitad, centro_x + mitad, centro_y + mitad)

    def _transform(self):
        xmin, ymin, xmax, ymax = self.bounds()
        width = float(max(1, self.width()))
        height = float(max(1, self.height()))
        span_x = max(xmax - xmin, 1e-6)
        span_y = max(ymax - ymin, 1e-6)
        scale = min(width / span_x, height / span_y) * 0.9
        return scale, 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)

    def world_to_pixel(self, x, y):
        """Píxel `(px, py)` del widget para el punto `(x, y)` del croquis (mm)."""
        scale, center_x, center_y = self._transform()
        return (
            0.5 * self.width() + (float(x) - center_x) * scale,
            0.5 * self.height() - (float(y) - center_y) * scale,
        )

    def pixel_to_world(self, px, py):
        """Punto `(x, y)` del croquis (mm) para el píxel `(px, py)` del widget."""
        scale, center_x, center_y = self._transform()
        if scale <= 1e-9:
            scale = 1.0
        return (
            center_x + (float(px) - 0.5 * self.width()) / scale,
            center_y - (float(py) - 0.5 * self.height()) / scale,
        )

    # --------------------------------------------------------- pintado ---

    def grid_step(self):
        """Paso de grilla en mm: 1, 2 o 5 × 10^k según el tamaño de la vista."""
        xmin, ymin, xmax, ymax = self.bounds()
        span = max(xmax - xmin, ymax - ymin, 1e-9)
        bruto = span / 10.0
        exponente = math.floor(math.log10(bruto)) if bruto > 0 else 0
        base = 10.0 ** exponente
        for factor in (1.0, 2.0, 5.0):
            if bruto <= factor * base:
                return float(factor * base)
        return float(10.0 * base)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        try:
            painter.fillRect(self.rect(), QtGui.QColor(250, 250, 248))
            self._paint_grid(painter)
            self._paint_axes(painter)
            sketch = self._panel.sketch
            if sketch is not None:
                points = self._panel.display_points()
                radii = self._panel.display_radii()
                self._paint_entities(painter, sketch, points, radii)
                self._paint_preview(painter)
                self._paint_points(painter, points)
                self._paint_labels(painter, sketch, points)
            else:
                self._paint_preview(painter)
        finally:
            painter.end()

    def _paint_grid(self, painter):
        """Grilla de fondo con paso `grid_step()`."""
        paso = self.grid_step()
        if paso <= 0:
            return
        xmin, ymin, xmax, ymax = self.bounds()
        pen = QtGui.QPen(QtGui.QColor(232, 232, 226))
        pen.setWidth(1)
        painter.setPen(pen)
        inicio_x = math.floor(xmin / paso) * paso
        inicio_y = math.floor(ymin / paso) * paso
        x = inicio_x
        while x <= xmax + paso:
            px, _ = self.world_to_pixel(x, 0.0)
            painter.drawLine(QtCore.QPointF(px, 0.0), QtCore.QPointF(px, float(self.height())))
            x += paso
        y = inicio_y
        while y <= ymax + paso:
            _, py = self.world_to_pixel(0.0, y)
            painter.drawLine(QtCore.QPointF(0.0, py), QtCore.QPointF(float(self.width()), py))
            y += paso

    def _paint_preview(self, painter):
        """Geometría provisoria (rubber band) del dibujo en curso."""
        items = self._panel.preview_items()
        if not items:
            return
        pen = QtGui.QPen(QtGui.QColor(0, 150, 180))
        pen.setWidth(1)
        pen.setStyle(QtCore.Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        scale = self._transform()[0]
        for item in items:
            tipo = item.get("kind")
            if tipo == "line":
                x1, y1 = self.world_to_pixel(*item["p1"])
                x2, y2 = self.world_to_pixel(*item["p2"])
                painter.drawLine(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2))
            elif tipo == "rectangle":
                x1, y1 = self.world_to_pixel(item["x0"], item["y1"])
                x2, y2 = self.world_to_pixel(item["x1"], item["y0"])
                painter.drawRect(QtCore.QRectF(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2)))
            elif tipo == "circle":
                cx, cy = self.world_to_pixel(*item["center"])
                painter.drawEllipse(
                    QtCore.QPointF(cx, cy),
                    float(item["radius"]) * scale,
                    float(item["radius"]) * scale,
                )

    def _paint_axes(self, painter):
        pen = QtGui.QPen(QtGui.QColor(215, 215, 210))
        pen.setWidth(1)
        painter.setPen(pen)
        origin = self.world_to_pixel(0.0, 0.0)
        painter.drawLine(QtCore.QPointF(0.0, origin[1]), QtCore.QPointF(float(self.width()), origin[1]))
        painter.drawLine(QtCore.QPointF(origin[0], 0.0), QtCore.QPointF(origin[0], float(self.height())))

    def _paint_entities(self, painter, sketch, points, radii):
        pen = QtGui.QPen(QtGui.QColor(30, 60, 120))
        pen.setWidth(2)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        for entity in sketch.entities:
            if isinstance(entity, Line):
                self._paint_segment(painter, points, entity.p1, entity.p2)
            elif isinstance(entity, Circle):
                center = points.get(str(entity.center))
                if center is None:
                    continue
                radius = float(radii.get(str(entity.id), entity.radius))
                x, y = self.world_to_pixel(*center)
                scale = self._transform()[0]
                painter.drawEllipse(QtCore.QPointF(x, y), radius * scale, radius * scale)
            elif isinstance(entity, Arc):
                center = points.get(str(entity.center))
                start = points.get(str(entity.start))
                end = points.get(str(entity.end))
                if center is None or start is None or end is None:
                    continue
                muestreo = arc_points(center, start, end, samples=24)
                pixeles = [self.world_to_pixel(x, y) for x, y in muestreo]
                camino = QtGui.QPainterPath()
                camino.moveTo(QtCore.QPointF(*pixeles[0]))
                for pixel in pixeles[1:]:
                    camino.lineTo(QtCore.QPointF(*pixel))
                painter.drawPath(camino)
            elif isinstance(entity, Spline):
                for index in range(len(entity.points) - 1):
                    self._paint_segment(
                        painter, points, entity.points[index], entity.points[index + 1]
                    )
                if entity.closed and len(entity.points) > 2:
                    self._paint_segment(
                        painter, points, entity.points[-1], entity.points[0]
                    )

    def _paint_segment(self, painter, points, first_id, second_id):
        first = points.get(str(first_id))
        second = points.get(str(second_id))
        if first is None or second is None:
            return
        x1, y1 = self.world_to_pixel(*first)
        x2, y2 = self.world_to_pixel(*second)
        painter.drawLine(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2))

    def _paint_points(self, painter, points):
        for pid, position in points.items():
            x, y = self.world_to_pixel(*position)
            fixed = False
            sketch = self._panel.sketch
            if sketch is not None:
                point = sketch.point_map().get(str(pid))
                fixed = bool(point is not None and point.fixed)
            painter.setPen(QtGui.QPen(QtGui.QColor(180, 40, 40)))
            seleccionado = str(pid) == str(self._panel.selected_point)
            painter.setBrush(
                QtGui.QColor(0, 170, 220) if seleccionado
                else (QtGui.QColor(180, 40, 40) if fixed else QtGui.QColor(255, 255, 255))
            )
            radio = 4.5 if seleccionado else 3.0
            painter.drawEllipse(QtCore.QPointF(x, y), radio, radio)

    def _paint_labels(self, painter, sketch, points):
        painter.setPen(QtGui.QPen(QtGui.QColor(110, 110, 110)))
        font = painter.font()
        font.setPointSize(9)
        painter.setFont(font)
        for pid, position in points.items():
            x, y = self.world_to_pixel(*position)
            painter.drawText(QtCore.QPointF(x + 5.0, y - 5.0), str(pid))

    # --------------------------------------------------------- mouse ----

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            position = event.position() if hasattr(event, "position") else event.pos()
            world_x, world_y = self.pixel_to_world(float(position.x()), float(position.y()))
            if self._panel.tool == "select":
                point_id = self._panel._nearest_point(world_x, world_y)
                if point_id is not None:
                    self._drag = point_id
                    self._panel.select_point(point_id)
                    return
                entity_id = self._panel._nearest_entity(world_x, world_y)
                self._panel.select_entity(entity_id)
                return
            self.pointClicked.emit(float(world_x), float(world_y))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        position = event.position() if hasattr(event, "position") else event.pos()
        world_x, world_y = self.pixel_to_world(float(position.x()), float(position.y()))
        self.pointHovered.emit(float(world_x), float(world_y))
        if self._drag is not None:
            self._panel.move_point(self._drag, float(world_x), float(world_y))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag is not None:
            self._drag = None
            self._panel.end_drag()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        """Supr / Backspace borran la entidad o el punto seleccionado."""
        if event.key() in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace):
            self._panel.delete_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.doubleClicked.emit()
        super().mouseDoubleClickEvent(event)


# --------------------------------------------------------------- panel ----


class SketchPanel(QtWidgets.QWidget):
    """Panel de croquis 2D (ver docstring del módulo para el contrato completo)."""

    #: Emitida con el `SolveResult` después de cada `solve()` convergido.
    solved = QtCore.Signal(object)
    #: Emitida con el `SolveResult` en conflicto (croquis sobre-restringido).
    conflictDetected = QtCore.Signal(object)

    def __init__(self, document=None, feature_id=None, parent=None):
        super().__init__(parent)
        if document is None:
            from ..core.model import Document

            document = Document(name="documento vacío")
        self.doc = document
        self.feature_id = None
        self.sketch = None
        self.dimensions = {}
        self._result = None
        self._tool = "rectangle"
        self._pending = None
        self._pending_points = []
        self._pending_arc = []
        self._polyline_points = []
        self._clicks = []
        self._spline_points = []
        self._fillet_lines = []
        self._dim_points = []
        self._hover = None
        self.sides = 6
        self.mirror_axis = "x"
        self.selected_point = None
        self.selected_entity = None
        self._last_line = None
        self._last_circle = None
        self._build_ui()
        if feature_id is not None:
            self.enter_sketch(feature_id)
        self._refresh()

    # ------------------------------------------------------------- UI ----

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        self.canvas = _SketchCanvas(self)
        self.canvas.pointClicked.connect(self._on_canvas_click)
        self.canvas.doubleClicked.connect(self._on_double_click)
        self.canvas.pointHovered.connect(self.set_hover)
        layout.addWidget(self.canvas, 1)

        # Barra de iconos agrupada (M13, S1): Crear / Modificar / Restricciones.
        barra = QtWidgets.QGridLayout()
        barra.setHorizontalSpacing(10)
        barra.setVerticalSpacing(2)
        self.tool_buttons = {}
        self.tool_groups = {}
        for grupo, nombres in TOOL_GROUPS.items():
            grupo_widget = QtWidgets.QWidget(self)
            grupo_layout = QtWidgets.QHBoxLayout(grupo_widget)
            grupo_layout.setContentsMargins(0, 0, 6, 0)
            grupo_layout.setSpacing(2)
            titulo = QtWidgets.QLabel(GROUP_LABELS.get(grupo, grupo), grupo_widget)
            fuente = titulo.font()
            fuente.setPointSize(max(8, fuente.pointSize() - 2))
            fuente.setBold(True)
            titulo.setFont(fuente)
            grupo_layout.addWidget(titulo)
            claves = []
            for nombre in nombres:
                boton = QtWidgets.QToolButton(grupo_widget)
                boton.setIcon(tool_icon(nombre))
                boton.setIconSize(QtCore.QSize(24, 24))
                boton.setToolTip(TOOL_LABELS.get(nombre, nombre))
                boton.setAccessibleName(TOOL_LABELS.get(nombre, nombre))
                boton.setCheckable(True)
                boton.setAutoRaise(True)
                boton.clicked.connect(
                    lambda _checked=False, _nombre=nombre: self.set_tool(_nombre)
                )
                self.tool_buttons[nombre] = boton
                claves.append(nombre)
                grupo_layout.addWidget(boton)
            if grupo == "modificar":
                self.delete_button = QtWidgets.QToolButton(grupo_widget)
                self.delete_button.setIcon(tool_icon("delete"))
                self.delete_button.setIconSize(QtCore.QSize(24, 24))
                self.delete_button.setToolTip("Borrar seleccionado")
                self.delete_button.setAccessibleName("Borrar seleccionado")
                self.delete_button.setAutoRaise(True)
                self.delete_button.clicked.connect(
                    lambda _checked=False: self.delete_selection()
                )
                grupo_layout.addWidget(self.delete_button)
            self.tool_groups[grupo] = claves
            if grupo == "crear":
                barra.addWidget(grupo_widget, 0, 0, 1, 1)
                fila = QtWidgets.QHBoxLayout()
                fila.setContentsMargins(0, 0, 0, 0)
                fila.setSpacing(10)
                barra.addLayout(fila, 1, 0, 1, 1)
            else:
                fila.addWidget(grupo_widget)
        fila.addStretch(1)
        barra.setColumnStretch(0, 1)
        layout.addLayout(barra)

        controls = QtWidgets.QGridLayout()
        controls.setVerticalSpacing(2)
        fila_controles = QtWidgets.QHBoxLayout()
        fila_cotas = QtWidgets.QHBoxLayout()
        self.tool_combo = QtWidgets.QComboBox(self)
        for name in TOOLS:
            self.tool_combo.addItem(TOOL_LABELS.get(name, name), name)
        self.tool_combo.currentIndexChanged.connect(self._on_tool_index_changed)
        fila_controles.addWidget(QtWidgets.QLabel("Herramienta:", self))
        fila_controles.addWidget(self.tool_combo, 1)

        self.distance_spin = QtWidgets.QDoubleSpinBox(self)
        self.distance_spin.setDecimals(3)
        self.distance_spin.setRange(0.0, 1000000.0)
        self.distance_spin.setValue(DEFAULT_DISTANCE_MM)
        self.distance_spin.setSuffix(" mm")
        fila_controles.addWidget(QtWidgets.QLabel("Distancia:", self))
        fila_controles.addWidget(self.distance_spin)

        self.sides_spin = QtWidgets.QSpinBox(self)
        self.sides_spin.setRange(3, 64)
        self.sides_spin.setValue(int(self.sides))
        self.sides_spin.valueChanged.connect(self._on_sides_changed)
        fila_controles.addWidget(QtWidgets.QLabel("Lados:", self))
        fila_controles.addWidget(self.sides_spin)

        self.fillet_radius = QtWidgets.QDoubleSpinBox(self)
        self.fillet_radius.setDecimals(3)
        self.fillet_radius.setRange(0.001, 1000000.0)
        self.fillet_radius.setValue(DEFAULT_FILLET_RADIUS_MM)
        self.fillet_radius.setSuffix(" mm")
        fila_cotas.addWidget(QtWidgets.QLabel("Redondeo:", self))
        fila_cotas.addWidget(self.fillet_radius)

        self.dimension_field = QtWidgets.QLineEdit(self)
        self.dimension_field.setPlaceholderText("cota mm")
        self.dimension_field.setMaximumWidth(80)
        self.dimension_field.returnPressed.connect(self._apply_dimension_field)
        fila_cotas.addWidget(QtWidgets.QLabel("Cota:", self))
        fila_cotas.addWidget(self.dimension_field)
        self.apply_dimension_button = QtWidgets.QPushButton("Aplicar cota", self)
        self.apply_dimension_button.clicked.connect(self._apply_dimension_field)
        fila_cotas.addWidget(self.apply_dimension_button)

        self.solve_button = QtWidgets.QPushButton("Resolver", self)
        self.solve_button.clicked.connect(self.solve)
        fila_cotas.addWidget(self.solve_button)
        fila_cotas.addStretch(1)
        controls.addLayout(fila_controles, 0, 0)
        controls.addLayout(fila_cotas, 1, 0)
        layout.addLayout(controls)

        self.report_label = QtWidgets.QLabel(self)
        self.report_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        layout.addWidget(self.report_label)
        self.status_label = QtWidgets.QLabel(self)
        layout.addWidget(self.status_label)

    def _refresh(self):
        """Actualiza lienzo, estado y reporte del solver."""
        self.canvas.update()
        if hasattr(self, "status_label"):
            self.status_label.setText(self.status_text())
        if hasattr(self, "report_label"):
            self.report_label.setText(self.report_text())

    # --------------------------------------------------------- entrada ---

    @QtCore.Slot(str)
    def enter_sketch(self, feature_id):
        """Entra al croquis de la feature `"sketch"` `feature_id` y lo devuelve."""
        feature = self.doc.features.get(feature_id)
        if feature is None:
            raise Hk3dError("feature inexistente en el documento: %r" % (feature_id,))
        if getattr(feature, "type", None) != "sketch":
            raise Hk3dError(
                "la feature %r no es un croquis (type=%r)"
                % (feature_id, getattr(feature, "type", None))
            )
        self.feature_id = str(feature_id)
        self.sketch = Sketch.from_dict(feature.params)
        self.dimensions = _sketch_dimensions(feature.params)
        self._result = None
        self._pending = None
        self._pending_points = []
        self._refresh()
        return self.sketch

    def sketch_params(self):
        """`params` que se escriben en la feature: `Sketch.to_dict()` + dimensiones."""
        params = self.sketch.to_dict() if self.sketch is not None else {}
        params.update(self.dimensions)
        return params

    def display_points(self):
        """`{id: (x, y)}` a dibujar: la geometría resuelta si el último `solve()` convergió."""
        if self.sketch is None:
            return {}
        points = dict(
            (str(point.id), (float(point.x), float(point.y)))
            for point in self.sketch.points
        )
        if self._result is not None and self._result.converged:
            points.update(
                (str(pid), (float(xy[0]), float(xy[1])))
                for pid, xy in self._result.points.items()
            )
        return points

    def display_radii(self):
        """`{id: radio}` a dibujar (resuelto si el último `solve()` convergió)."""
        if self.sketch is None:
            return {}
        radii = {}
        for entity in self.sketch.entities:
            if isinstance(entity, Circle):
                radii[str(entity.id)] = float(entity.radius)
        if self._result is not None and self._result.converged:
            radii.update(
                (str(eid), float(value)) for eid, value in self._result.radii.items()
            )
        return radii

    # ------------------------------------------------------ herramientas --

    @property
    def tool(self):
        """Herramienta activa del mouse (una de `TOOLS`)."""
        return self._tool

    @QtCore.Slot(str)
    def set_tool(self, name):
        """Selecciona la herramienta del mouse (`TOOLS`) y devuelve su nombre."""
        if name not in TOOLS:
            raise ValueError("herramienta de croquis desconocida: %r" % (name,))
        self._tool = name
        self._pending = None
        self._pending_points = []
        self._pending_arc = []
        self._clicks = []
        if name != "polyline":
            self._polyline_points = []
        if name != "spline":
            self._spline_points = []
        if name != "dimension":
            self._dim_points = []
        index = TOOLS.index(name)
        if self.tool_combo.currentIndex() != index:
            self.tool_combo.blockSignals(True)
            self.tool_combo.setCurrentIndex(index)
            self.tool_combo.blockSignals(False)
        for clave, boton in getattr(self, "tool_buttons", {}).items():
            if boton.isChecked() != (clave == name):
                boton.blockSignals(True)
                boton.setChecked(clave == name)
                boton.blockSignals(False)
        self._fillet_lines = []
        self._refresh()
        return name

    @QtCore.Slot(int)
    @QtCore.Slot(int)
    def _on_sides_changed(self, value):
        """Cantidad de lados del polígono regular."""
        self.sides = int(value)
        return self.sides

    @QtCore.Slot()
    def _on_double_click(self):
        """Doble clic: cierra la polilínea o termina la spline en curso."""
        if self._tool == "polyline":
            return self.close_polyline()
        if self._tool == "spline":
            return self.finish_spline()
        return None

    def finish_spline(self):
        """Termina la spline en curso (cerrada) con los puntos juntados."""
        if len(self._spline_points) < 3:
            self._spline_points = []
            self._refresh()
            return None
        ids = list(self._spline_points)
        self._spline_points = []
        return self.add_spline(ids, closed=True)

    @QtCore.Slot(float, float, float, float, float, float)
    def draw_ellipse(self, cx, cy, ax, ay, bx, by):
        """Elipse por centro, extremo del semieje mayor y punto del semieje menor.

        Se representa con una `Spline` cerrada de 8 puntos (el contorno la
        muestrea con Catmull-Rom para extruirla).
        """
        self._require_sketch()
        cx, cy, ax, ay = float(cx), float(cy), float(ax), float(ay)
        a = ((ax - cx) ** 2 + (ay - cy) ** 2) ** 0.5
        if a <= 0.0:
            return None
        ux, uy = (ax - cx) / a, (ay - cy) / a
        b = abs((float(bx) - cx) * (-uy) + (float(by) - cy) * ux)
        if b <= 0.0:
            return None
        ids = []
        for indice in range(8):
            angulo = 2.0 * math.pi * indice / 8.0
            x = cx + a * math.cos(angulo) * ux - b * math.sin(angulo) * uy
            y = cy + a * math.cos(angulo) * uy + b * math.sin(angulo) * ux
            ids.append(self.add_point(x, y))
        return self.add_spline(ids, closed=True)

    # ----------------------------------------------- cota con el mouse ----

    def _valor_cota(self):
        """Valor escrito en el campo Cota (o None si está vacío / inválido)."""
        texto = (self.dimension_field.text() or "").strip().replace(",", ".")
        if not texto:
            return None
        try:
            return float(texto)
        except ValueError:
            return None

    def measure(self, entity_id):
        """Mide una entidad: `{"length": mm}` o `{"radius": mm}` (o None)."""
        if self.sketch is None:
            return None
        for entity in self.sketch.entities:
            if str(entity.id) != str(entity_id):
                continue
            puntos = self.display_points()
            if isinstance(entity, Line):
                a = puntos.get(str(entity.p1))
                b = puntos.get(str(entity.p2))
                if a is None or b is None:
                    return None
                return {"length": ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5}
            if isinstance(entity, Circle):
                radios = self.display_radii()
                return {"radius": float(radios.get(str(entity.id), entity.radius))}
        return None

    def dimension_click(self, x, y):
        """Cota con el mouse: clic en una línea/círculo (o en dos puntos).

        Usa el valor del campo Cota si hay uno; si está vacío, acota con la
        medida actual. Después resuelve: el croquis se acomoda a la cota.
        """
        self._require_sketch()
        valor = self._valor_cota()
        point_id = self._nearest_point(x, y)
        if point_id is not None:
            if not self._dim_points:
                self._dim_points = [point_id]
                self.select_point(point_id)
                return None
            primero = self._dim_points[0]
            self._dim_points = []
            if str(primero) == str(point_id):
                return None
            return self._cota_distancia(primero, point_id, valor)
        entity_id = self._nearest_entity(x, y)
        if entity_id is None:
            return None
        entidad = None
        for candidate in self.sketch.entities:
            if str(candidate.id) == str(entity_id):
                entidad = candidate
                break
        if entidad is None:
            return None
        if isinstance(entidad, Line):
            return self._cota_distancia(entidad.p1, entidad.p2, valor)
        if isinstance(entidad, Circle):
            actual = float(self.display_radii().get(str(entidad.id), entidad.radius))
            return self._cota_radio(str(entidad.id), valor if valor is not None else actual)
        return None

    def _cota_distancia(self, p1, p2, valor):
        """Agrega la cota de distancia entre dos puntos y resuelve."""
        if valor is None:
            puntos = self.display_points()
            a = puntos.get(str(p1))
            b = puntos.get(str(p2))
            if a is None or b is None:
                return None
            valor = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
        constraint_id = self.add_distance(p1, p2, float(valor))
        self.solve()
        return constraint_id

    def _cota_radio(self, entity_id, valor):
        """Agrega la cota de radio a un círculo y resuelve."""
        constraint_id = self.add_radius(entity_id, float(valor))
        self.solve()
        return constraint_id

    @QtCore.Slot()
    def _apply_dimension_field(self):
        """Aplica la cota escrita en el campo al último trazo (Enter o botón)."""
        texto = (self.dimension_field.text() or "").strip().replace(",", ".")
        if not texto:
            return None
        try:
            valor = float(texto)
        except ValueError:
            return None
        return self.apply_last_dimension(valor)

    def _on_tool_index_changed(self, index):
        if 0 <= index < len(TOOLS):
            self.set_tool(TOOLS[index])

    def _on_canvas_click(self, x, y):
        """Despacha el clic del lienzo a los slots públicos de edición."""
        if self.sketch is None:
            return None
        self._require_sketch()
        x, y = float(x), float(y)
        if self._tool == "rectangle":
            if self._pending is None:
                self._pending = (x, y)
                return
            x0, y0 = self._pending
            self._pending = None
            self.draw_rectangle(x0, y0, x, y)
            return
        if self._tool == "line":
            if self._pending is None:
                self._pending = (x, y)
                return
            x0, y0 = self._pending
            self._pending = None
            self.draw_line(x0, y0, x, y)
            return
        if self._tool == "circle":
            if self._pending is None:
                self._pending = (x, y)
                return
            cx, cy = self._pending
            self._pending = None
            self.draw_circle(cx, cy, ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5)
            return
        if self._tool == "arc":
            self._pending_arc.append((x, y))
            if len(self._pending_arc) < 3:
                return
            (cx, cy), (sx, sy), (ex, ey) = self._pending_arc[:3]
            self._pending_arc = []
            self.draw_arc(cx, cy, sx, sy, ex, ey)
            return
        if self._tool == "polyline":
            self.polyline_click(x, y)
            return
        if self._tool == "point":
            self.add_point(x, y)
            return
        if self._tool == "spline":
            self._spline_points.append(self._point_for_click(x, y))
            self._refresh()
            return
        if self._tool == "ellipse":
            self._clicks.append((x, y))
            if len(self._clicks) < 3:
                return
            (cx, cy), (ax, ay), (bx, by) = self._clicks[:3]
            self._clicks = []
            self.draw_ellipse(cx, cy, ax, ay, bx, by)
            return
        if self._tool == "rect3":
            self._clicks.append((x, y))
            if len(self._clicks) < 3:
                return
            (x0, y0), (x1, y1), (x2, y2) = self._clicks[:3]
            self._clicks = []
            self.draw_rectangle3(x0, y0, x1, y1, x2, y2)
            return
        if self._tool == "polygon":
            self._clicks.append((x, y))
            if len(self._clicks) < 2:
                return
            (cx, cy), (vx, vy) = self._clicks[:2]
            self._clicks = []
            self.draw_polygon(cx, cy, vx, vy, self.sides)
            return
        if self._tool == "slot":
            self._clicks.append((x, y))
            if len(self._clicks) < 3:
                return
            (ax, ay), (bx, by), (px, py) = self._clicks[:3]
            self._clicks = []
            self.draw_slot(ax, ay, bx, by, px, py)
            return
        if self._tool == "trim":
            self.trim_at(x, y)
            return
        if self._tool == "fillet":
            self._fillet_click(x, y)
            return
        if self._tool == "offset":
            entity_id = self._nearest_entity(x, y)
            if entity_id is not None:
                self.offset_entity(entity_id, float(self.distance_spin.value()))
            return
        if self._tool == "mirror":
            entity_id = self._nearest_entity(x, y)
            if entity_id is not None:
                self.mirror_entity(entity_id, self.mirror_axis)
            return
        if self._tool == "dimension":
            self.dimension_click(x, y)
            return
        point_id = self._nearest_point(x, y)
        if point_id is None:
            return
        self._pending_points.append(point_id)
        if len(self._pending_points) < 2:
            return
        first, second = self._pending_points[:2]
        self._pending_points = []
        if self._tool == "coincident":
            self.add_coincident(first, second)
        elif self._tool == "horizontal":
            self.add_horizontal(first, second)
        elif self._tool == "vertical":
            self.add_vertical(first, second)
        elif self._tool == "distance":
            self.add_distance(first, second, float(self.distance_spin.value()))

    def _snap_point(self, x, y):
        """Id de un punto existente a ≤ `POINT_PICK_PX` píxeles del clic (o None)."""
        target = self.canvas.world_to_pixel(float(x), float(y))
        best, best_distance = None, None
        for pid, position in self.display_points().items():
            pixel = self.canvas.world_to_pixel(*position)
            distance = (
                (pixel[0] - target[0]) ** 2 + (pixel[1] - target[1]) ** 2
            ) ** 0.5
            if best_distance is None or distance < best_distance:
                best, best_distance = pid, distance
        if best_distance is not None and best_distance <= POINT_PICK_PX:
            return best
        return None

    def _point_for_click(self, x, y):
        """Reutiliza el punto existente si el clic cae cerca; si no, crea uno."""
        snapped = self._snap_point(x, y)
        if snapped is not None:
            return snapped
        return self.add_point(float(x), float(y))

    @QtCore.Slot(float, float, float, float)
    def draw_line(self, x0, y0, x1, y1):
        """Dibuja una línea entre dos clics (con snap a puntos existentes)."""
        self._require_sketch()
        p1 = self._point_for_click(x0, y0)
        p2 = self._point_for_click(x1, y1)
        if p1 == p2:
            return None
        line_id = self.add_line(p1, p2)
        self._last_line = (p1, p2)
        self._last_circle = None
        self._inferir_restricciones(p1, p2)
        return line_id

    def _tolerancia_inferencia(self):
        """Tolerancia (mm) para inferir horizontal/vertical al dibujar: 5 px."""
        return self._tolerance_world() * 0.5

    def _inferir_restricciones(self, p1, p2):
        """Auto-restricción estilo SolidWorks: si el trazo es casi horizontal/vertical."""
        puntos = self.display_points()
        if str(p1) not in puntos or str(p2) not in puntos:
            return None
        x1, y1 = puntos[str(p1)]
        x2, y2 = puntos[str(p2)]
        tolerancia = self._tolerancia_inferencia()
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dy <= tolerancia and dx > tolerancia:
            return self.add_horizontal(p1, p2)
        if dx <= tolerancia and dy > tolerancia:
            return self.add_vertical(p1, p2)
        return None

    # --------------------------------------------------- más herramientas --

    @QtCore.Slot(float, float, float, float)
    def draw_rectangle3(self, x0, y0, x1, y1, x2, y2):
        """Rectángulo de 3 puntos (girado): lado p1-p2 y ancho según p3."""
        self._require_sketch()
        dx, dy = float(x1) - float(x0), float(y1) - float(y0)
        largo = (dx * dx + dy * dy) ** 0.5
        if largo <= 0.0:
            return None
        nx, ny = -dy / largo, dx / largo
        ancho = (float(x2) - float(x0)) * nx + (float(y2) - float(y0)) * ny
        if abs(ancho) <= 0.0:
            return None
        esquinas = [
            (float(x0), float(y0)),
            (float(x1), float(y1)),
            (float(x1) + nx * ancho, float(y1) + ny * ancho),
            (float(x0) + nx * ancho, float(y0) + ny * ancho),
        ]
        ids = [self.add_point(px, py) for px, py in esquinas]
        lineas = []
        for indice in range(4):
            lineas.append(self.add_line(ids[indice], ids[(indice + 1) % 4]))
        self._refresh()
        return lineas

    @QtCore.Slot(float, float, float, float, int)
    def draw_polygon(self, cx, cy, vx, vy, sides=None):
        """Polígono regular de `sides` lados: centro y un vértice."""
        self._require_sketch()
        n = int(sides if sides is not None else self.sides)
        if n < 3:
            return None
        radio = ((float(vx) - float(cx)) ** 2 + (float(vy) - float(cy)) ** 2) ** 0.5
        if radio <= 0.0:
            return None
        angulo0 = math.atan2(float(vy) - float(cy), float(vx) - float(cx))
        ids = []
        for indice in range(n):
            angulo = angulo0 + 2.0 * math.pi * indice / n
            ids.append(
                self.add_point(
                    float(cx) + radio * math.cos(angulo),
                    float(cy) + radio * math.sin(angulo),
                )
            )
        lineas = []
        for indice in range(n):
            lineas.append(self.add_line(ids[indice], ids[(indice + 1) % n]))
        self._refresh()
        return lineas

    @QtCore.Slot(float, float, float, float, float, float)
    def draw_slot(self, ax, ay, bx, by, px, py):
        """Ranura: centros A y B del eje y un punto P para el radio.

        Se arma con líneas (dos rectas y dos semicírculos muestreados en
        segmentos) para que el contorno sea extraíble como perfil.
        """
        self._require_sketch()
        ax, ay, bx, by = float(ax), float(ay), float(bx), float(by)
        dx, dy = bx - ax, by - ay
        largo = (dx * dx + dy * dy) ** 0.5
        if largo <= 0.0:
            return None
        ux, uy = dx / largo, dy / largo
        nx, ny = -uy, ux
        radio = (float(px) - ax) * nx + (float(py) - ay) * ny
        radio = abs(radio)
        if radio <= 0.0:
            return None
        pasos = 8
        puntos = []
        # recta superior A->B
        a_top = (ax + nx * radio, ay + ny * radio)
        b_top = (bx + nx * radio, by + ny * radio)
        b_bot = (bx - nx * radio, by - ny * radio)
        a_bot = (ax - nx * radio, ay - ny * radio)
        puntos.append(a_top)
        puntos.append(b_top)
        # semicírculo alrededor de B (de +n a -n pasando por +u)
        for indice in range(1, pasos):
            angulo = math.pi * indice / pasos
            puntos.append(
                (
                    bx + (nx * radio) * math.cos(angulo) + ux * radio * math.sin(angulo),
                    by + (ny * radio) * math.cos(angulo) + uy * radio * math.sin(angulo),
                )
            )
        puntos.append(b_bot)
        puntos.append(a_bot)
        # semicírculo alrededor de A (de -n a +n pasando por -u)
        for indice in range(1, pasos):
            angulo = math.pi * indice / pasos
            puntos.append(
                (
                    ax - (nx * radio) * math.cos(angulo) - ux * radio * math.sin(angulo),
                    ay - (ny * radio) * math.cos(angulo) - uy * radio * math.sin(angulo),
                )
            )
        ids = [self.add_point(px_, py_) for px_, py_ in puntos]
        lineas = []
        for indice in range(len(ids)):
            lineas.append(self.add_line(ids[indice], ids[(indice + 1) % len(ids)]))
        self._refresh()
        return lineas

    # --------------------------------------------------------- edición -----

    def offset_entity(self, entity_id, distance):
        """Desfase: copia paralela de una línea o círculo a `distance` mm."""
        self._require_sketch()
        objetivo = str(entity_id)
        distancia = float(distance)
        puntos = self.display_points()
        radios = self.display_radii()
        for entity in list(self.sketch.entities):
            if str(entity.id) != objetivo:
                continue
            if isinstance(entity, Line):
                a = puntos.get(str(entity.p1))
                b = puntos.get(str(entity.p2))
                if a is None or b is None:
                    return None
                dx, dy = float(b[0]) - float(a[0]), float(b[1]) - float(a[1])
                largo = (dx * dx + dy * dy) ** 0.5
                if largo <= 0.0:
                    return None
                nx, ny = -dy / largo * distancia, dx / largo * distancia
                pa = self.add_point(float(a[0]) + nx, float(a[1]) + ny)
                pb = self.add_point(float(b[0]) + nx, float(b[1]) + ny)
                return self.add_line(pa, pb)
            if isinstance(entity, Circle):
                centro = puntos.get(str(entity.center))
                if centro is None:
                    return None
                radio = float(radios.get(str(entity.id), entity.radius)) + distancia
                if radio <= 0.0:
                    return None
                centro_nuevo = self.add_point(centro[0], centro[1])
                return self.add_circle(centro_nuevo, radio)
        return None

    def mirror_entity(self, entity_id, axis="x"):
        """Espejo de una línea o círculo respecto del eje X o Y."""
        self._require_sketch()
        objetivo = str(entity_id)
        eje = str(axis).lower()
        if eje not in ("x", "y"):
            raise ValueError("eje de espejo inválido: %r" % (axis,))

        def reflejar(punto):
            x, y = float(punto[0]), float(punto[1])
            return (x, -y) if eje == "x" else (-x, y)

        puntos = self.display_points()
        radios = self.display_radii()
        for entity in list(self.sketch.entities):
            if str(entity.id) != objetivo:
                continue
            if isinstance(entity, Line):
                a = puntos.get(str(entity.p1))
                b = puntos.get(str(entity.p2))
                if a is None or b is None:
                    return None
                pa = self.add_point(*reflejar(a))
                pb = self.add_point(*reflejar(b))
                return self.add_line(pa, pb)
            if isinstance(entity, Circle):
                centro = puntos.get(str(entity.center))
                if centro is None:
                    return None
                radio = float(radios.get(str(entity.id), entity.radius))
                centro_nuevo = self.add_point(*reflejar(centro))
                return self.add_circle(centro_nuevo, radio)
        return None

    def trim_at(self, x, y):
        """Recortar: parte la línea bajo el cursor en sus intersecciones.

        Si la línea no cruza ninguna otra, la borra. Devuelve las líneas que
        quedaron en lugar de la recortada (0, 1 o 2).
        """
        self._require_sketch()
        entity_id = self._nearest_entity(x, y)
        if entity_id is None:
            return None
        puntos = self.display_points()
        lineas = [e for e in self.sketch.entities if isinstance(e, Line)]
        objetivo = None
        for entity in lineas:
            if str(entity.id) == str(entity_id):
                objetivo = entity
                break
        if objetivo is None:
            # círculo (u otra entidad): se borra entera
            self.select_entity(entity_id)
            return self.delete_selected()
        a = puntos.get(str(objetivo.p1))
        b = puntos.get(str(objetivo.p2))
        if a is None or b is None:
            return None
        ax, ay, bx, by = float(a[0]), float(a[1]), float(b[0]), float(b[1])
        dx, dy = bx - ax, by - ay
        largo2 = dx * dx + dy * dy
        if largo2 <= 1e-12:
            return None
        tc = ((float(x) - ax) * dx + (float(y) - ay) * dy) / largo2
        tc = max(0.0, min(1.0, tc))
        cortes = {0.0, 1.0}
        for otra in lineas:
            if str(otra.id) == str(objetivo.id):
                continue
            c = puntos.get(str(otra.p1))
            d = puntos.get(str(otra.p2))
            if c is None or d is None:
                continue
            t = _interseccion_parametro(
                ax, ay, dx, dy, float(c[0]), float(c[1]),
                float(d[0]) - float(c[0]), float(d[1]) - float(c[1]),
            )
            if t is not None:
                cortes.add(t)
        ordenados = sorted(cortes)
        intervalo = 0
        for indice in range(len(ordenados) - 1):
            if ordenados[indice] <= tc <= ordenados[indice + 1]:
                intervalo = indice
                break
        tramos = []
        for indice in range(len(ordenados) - 1):
            if indice == intervalo:
                continue
            tramos.append((ordenados[indice], ordenados[indice + 1]))

        self.sketch.entities = [e for e in self.sketch.entities if str(e.id) != str(objetivo.id)]
        nuevas = []
        for inicio, fin in tramos:
            if fin - inicio <= 1e-9:
                continue
            p_inicio = self.add_point(ax + dx * inicio, ay + dy * inicio)
            p_fin = self.add_point(ax + dx * fin, ay + dy * fin)
            nuevas.append(self.add_line(p_inicio, p_fin))
        self._drop_orphans()
        self._refresh()
        return nuevas

    @QtCore.Slot(float, float, float)
    def draw_circle(self, cx, cy, radius):
        """Círculo por centro `(cx, cy)` y `radius` (mm). Devuelve el id."""
        self._require_sketch()
        if float(radius) <= 0.0:
            return None
        centro = self._point_for_click(cx, cy)
        circle_id = self.add_circle(centro, float(radius))
        self._last_circle = (circle_id, float(radius))
        self._last_line = None
        return circle_id

    # ------------------------------------------------- preview y edición --

    @QtCore.Slot(float, float)
    def set_hover(self, x, y):
        """Posición del cursor para el preview en vivo."""
        self._hover = (float(x), float(y))
        if self.canvas is not None:
            self.canvas.update()
        return self._hover

    def preview_items(self):
        """Geometría provisoria (rubber band) según herramienta y punto pendiente."""
        if self.sketch is None or self._hover is None:
            return []
        x, y = self._hover
        items = []
        if self._tool == "rectangle" and self._pending is not None:
            x0, y0 = self._pending
            items.append({"kind": "rectangle", "x0": min(x0, x), "y0": min(y0, y),
                          "x1": max(x0, x), "y1": max(y0, y)})
        elif self._tool == "line" and self._pending is not None:
            items.append({"kind": "line", "p1": self._pending, "p2": (x, y)})
        elif self._tool == "circle" and self._pending is not None:
            cx, cy = self._pending
            items.append({"kind": "circle", "center": self._pending,
                          "radius": ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5})
        elif self._tool == "polyline" and self._polyline_points:
            ultimo = self.display_points().get(self._polyline_points[-1])
            if ultimo is not None:
                items.append({"kind": "line", "p1": ultimo, "p2": (x, y)})
        elif self._tool == "arc":
            if len(self._pending_arc) == 1:
                items.append({"kind": "line", "p1": self._pending_arc[0], "p2": (x, y)})
            elif len(self._pending_arc) == 2:
                centro, inicio = self._pending_arc[0], self._pending_arc[1]
                items.append({"kind": "line", "p1": centro, "p2": inicio})
                items.append({"kind": "line", "p1": centro, "p2": (x, y)})
        return items

    def _tolerance_world(self):
        """Tolerancia de pick (mm) equivalente a `POINT_PICK_PX` píxeles."""
        canvas = self.canvas
        x0, _ = canvas.world_to_pixel(0.0, 0.0)
        x1, _ = canvas.world_to_pixel(1.0, 0.0)
        escala = abs(float(x1) - float(x0))
        return POINT_PICK_PX / escala if escala > 1e-9 else POINT_PICK_PX

    def _nearest_entity(self, x, y):
        """Id de la entidad más cercana al punto `(x, y)` (dentro de la tolerancia)."""
        if self.sketch is None:
            return None
        tolerance = self._tolerance_world()
        puntos = self.display_points()
        radios = self.display_radii()
        best, best_distance = None, None
        for entity in self.sketch.entities:
            distancia = None
            if isinstance(entity, Line):
                a = puntos.get(str(entity.p1))
                b = puntos.get(str(entity.p2))
                if a is None or b is None:
                    continue
                ax, ay = float(a[0]), float(a[1])
                bx, by = float(b[0]), float(b[1])
                dx, dy = bx - ax, by - ay
                largo2 = dx * dx + dy * dy
                if largo2 <= 1e-12:
                    continue
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / largo2))
                distancia = ((x - (ax + t * dx)) ** 2 + (y - (ay + t * dy)) ** 2) ** 0.5
            elif isinstance(entity, Circle):
                centro = puntos.get(str(entity.center))
                if centro is None:
                    continue
                radio = float(radios.get(str(entity.id), entity.radius))
                d = ((x - centro[0]) ** 2 + (y - centro[1]) ** 2) ** 0.5
                distancia = abs(d - radio)
            if distancia is not None and distancia <= tolerance:
                if best_distance is None or distancia < best_distance:
                    best, best_distance = str(entity.id), distancia
        return best

    def select_point(self, point_id):
        """Selecciona un punto (y deselecciona entidades)."""
        self.selected_point = None if point_id is None else str(point_id)
        self.selected_entity = None
        self._refresh()
        return self.selected_point

    def select_entity(self, entity_id):
        """Selecciona una entidad (y deselecciona puntos)."""
        self.selected_entity = None if entity_id is None else str(entity_id)
        self.selected_point = None
        self._refresh()
        return self.selected_entity

    def selected(self):
        """Selección actual: `("point", id)`, `("entity", id)` o `None`."""
        if self.selected_point is not None:
            return ("point", self.selected_point)
        if self.selected_entity is not None:
            return ("entity", self.selected_entity)
        return None

    def move_point(self, point_id, x, y):
        """Mueve el punto `point_id` a `(x, y)` (arrastre) y redibuja."""
        self._require_sketch()
        objetivo = str(point_id)
        for point in self.sketch.points:
            if str(point.id) == objetivo:
                point.x = float(x)
                point.y = float(y)
                self._result = None
                self._refresh()
                return True
        return False

    def end_drag(self):
        """Fin del arrastre: resuelve y comitea si converge."""
        if self.sketch is None:
            return None
        return self.solve()

    def _drop_orphans(self):
        """Elimina puntos y restricciones que quedaron sin entidad."""
        usados = set()
        for otra in self.sketch.entities:
            usados.update(str(pid) for pid in otra.point_ids())
        self.sketch.points = [
            point for point in self.sketch.points if str(point.id) in usados
        ]
        self.sketch.constraints = [
            espec for espec in self.sketch.constraints
            if all(str(r) in usados for r in _point_refs(espec))
        ]

    @QtCore.Slot()
    def delete_selection(self):
        """Borra la entidad o el punto seleccionado y vuelve a resolver (botón/Supr)."""
        if self.sketch is None:
            return None
        ident = self.delete_selected()
        if ident is None:
            return None
        self.solve()
        return ident

    def delete_selected(self):
        """Borra la entidad o el punto seleccionado (y lo que dependa de él)."""
        self._require_sketch()
        seleccion = self.selected()
        if seleccion is None:
            return None
        tipo, ident = seleccion
        self.selected_point = None
        self.selected_entity = None
        if tipo == "entity":
            antes = len(self.sketch.entities)
            self.sketch.entities = [
                e for e in self.sketch.entities if str(e.id) != ident
            ]
            if len(self.sketch.entities) == antes:
                return None
        else:
            self.sketch.entities = [
                e for e in self.sketch.entities if ident not in {str(p) for p in e.point_ids()}
            ]
        self._drop_orphans()
        self._result = None
        self._refresh()
        return ident

    @QtCore.Slot(float)
    def apply_last_dimension(self, value):
        """Cota al vuelo: dimensión (distancia o radio) sobre el último trazo."""
        self._require_sketch()
        if self._last_line is not None:
            p1, p2 = self._last_line
            self._last_line = None
            constraint_id = self.add_distance(p1, p2, float(value))
            self.solve()
            return constraint_id
        if self._last_circle is not None:
            circle_id, _radio = self._last_circle
            self._last_circle = None
            constraint_id = self.add_radius(circle_id, float(value))
            self.solve()
            return constraint_id
        return None

    @QtCore.Slot(float, float, float, float, float, float)
    def draw_arc(self, cx, cy, sx, sy, ex, ey):
        """Arco por centro, inicio y fin (el fin se proyecta al radio del inicio)."""
        self._require_sketch()
        centro = self._point_for_click(cx, cy)
        inicio = self._point_for_click(sx, sy)
        radio = ((float(sx) - float(cx)) ** 2 + (float(sy) - float(cy)) ** 2) ** 0.5
        if radio <= 0.0:
            return None
        dx, dy = float(ex) - float(cx), float(ey) - float(cy)
        norma = (dx * dx + dy * dy) ** 0.5
        if norma <= 0.0:
            return None
        fin_x = float(cx) + dx / norma * radio
        fin_y = float(cy) + dy / norma * radio
        fin = self._point_for_click(fin_x, fin_y)
        if fin in (centro, inicio):
            return None
        return self.add_arc(centro, inicio, fin)

    def polyline_click(self, x, y):
        """Un clic de polilínea: punto nuevo + línea desde el punto anterior."""
        self._require_sketch()
        if not self._polyline_points:
            self._polyline_points = [self._point_for_click(x, y)]
            self._refresh()
            return self._polyline_points[0]
        anterior = self._polyline_points[-1]
        actual = self._point_for_click(x, y)
        if actual == anterior:
            return None
        self.add_line(anterior, actual)
        self._last_line = (anterior, actual)
        self._last_circle = None
        self._polyline_points.append(actual)
        self._refresh()
        return actual

    def close_polyline(self):
        """Cierra la polilínea en curso con una línea al primer punto."""
        if self._tool != "polyline" or len(self._polyline_points) < 3:
            return None
        primero, ultimo = self._polyline_points[0], self._polyline_points[-1]
        self._polyline_points = []
        if primero == ultimo:
            return None
        return self.add_line(ultimo, primero)

    def undo_last(self):
        """Elimina la última entidad agregada y los puntos que quedaron huérfanos."""
        self._require_sketch()
        if not self.sketch.entities:
            return None
        entidad = self.sketch.entities.pop()
        self._drop_orphans()
        self._polyline_points = []
        self._result = None
        self._refresh()
        return entidad.id

    def _nearest_point(self, x, y):
        """Id del punto del croquis más cercano al clic `(x, y)`, o `None`."""
        target = self.canvas.world_to_pixel(x, y)
        best = None
        best_distance = None
        for pid, position in self.display_points().items():
            pixel = self.canvas.world_to_pixel(*position)
            distance = (
                (pixel[0] - target[0]) ** 2 + (pixel[1] - target[1]) ** 2
            ) ** 0.5
            if best_distance is None or distance < best_distance:
                best = pid
                best_distance = distance
        if best_distance is None or best_distance > POINT_PICK_PX:
            return None
        return best

    # --------------------------------------------------------- entidades --

    def _require_sketch(self):
        if self.sketch is None:
            raise Hk3dError("no hay croquis abierto: llamá primero a enter_sketch(feature_id)")
        return self.sketch

    def _next_point_id(self):
        return _next_id([point.id for point in self.sketch.points], "p", start=0)

    def _next_entity_id(self, prefix):
        return _next_id([entity.id for entity in self.sketch.entities], prefix, start=1)

    def _next_constraint_id(self):
        return _next_id(
            [spec.get("id") for spec in self.sketch.constraints], "c", start=1
        )

    @QtCore.Slot(float, float, bool)
    def add_point(self, x, y, fixed=False):
        """Agrega un punto en `(x, y)` (mm) y devuelve su id."""
        self._require_sketch()
        point_id = self._next_point_id()
        self.sketch.points.append(
            Point(id=point_id, x=float(x), y=float(y), fixed=bool(fixed))
        )
        self._refresh()
        return point_id

    @QtCore.Slot(float, float, float, float)
    def draw_rectangle(self, x0, y0, x1, y1):
        """Dibuja el rectángulo `(x0, y0)-(x1, y1)` con 4 líneas y 8 puntos.

        Cada arista se crea con sus dos extremos propios, desalineados alrededor
        de la esquina según `RECTANGLE_OFFSETS` (el punto de la esquina inicial
        queda fijo); el croquis se cierra con las restricciones. Devuelve los
        ids de las 4 líneas en orden antihorario (inferior, derecha, superior,
        izquierda).
        """
        self._require_sketch()
        point_ids = []
        for index, (corner, offset) in enumerate(RECTANGLE_OFFSETS):
            corner_x, corner_y = _corner(corner[0], corner[1], x0, y0, x1, y1)
            point_id = self._next_point_id()
            self.sketch.points.append(
                Point(
                    id=point_id,
                    x=corner_x + offset[0],
                    y=corner_y + offset[1],
                    fixed=(index == 0),
                )
            )
            point_ids.append(point_id)
        line_ids = [
            self._add_entity(
                Line(
                    id=self._next_entity_id("L"),
                    p1=point_ids[first],
                    p2=point_ids[second],
                )
            )
            for first, second in RECTANGLE_EDGES
        ]
        self._refresh()
        return line_ids

    @QtCore.Slot(str, str)
    def add_line(self, p1, p2):
        """Agrega una `Line` entre los puntos `p1` y `p2` (ids) y devuelve su id."""
        self._require_sketch()
        return self._add_entity(
            Line(id=self._next_entity_id("L"), p1=str(p1), p2=str(p2))
        )

    @QtCore.Slot(str, float)
    def add_circle(self, center, radius):
        """Agrega un `Circle` con centro en el punto `center` (id) y devuelve su id."""
        self._require_sketch()
        return self._add_entity(
            Circle(
                id=self._next_entity_id("K"),
                center=str(center),
                radius=float(radius),
            )
        )

    @QtCore.Slot(str, str, str)
    def add_arc(self, center, start, end):
        """Agrega un `Arc` (centro, inicio y fin por id de punto) y devuelve su id."""
        self._require_sketch()
        return self._add_entity(
            Arc(
                id=self._next_entity_id("A"),
                center=str(center),
                start=str(start),
                end=str(end),
            )
        )

    @QtCore.Slot(object, bool)
    def add_spline(self, points, closed=False):
        """Agrega una `Spline` por los puntos `points` (ids) y devuelve su id."""
        self._require_sketch()
        return self._add_entity(
            Spline(
                id=self._next_entity_id("S"),
                points=[str(pid) for pid in points],
                closed=bool(closed),
            )
        )

    def _fillet_click(self, x, y):
        """Herramienta Redondeo: dos clics sobre las dos líneas de la esquina."""
        entity_id = self._nearest_entity(x, y)
        if entity_id is None:
            return None
        self._fillet_lines.append(str(entity_id))
        if len(self._fillet_lines) < 2:
            return None
        primera, segunda = self._fillet_lines[:2]
        self._fillet_lines = []
        if primera == segunda:
            return None
        try:
            arco_id = self.add_fillet(
                primera, segunda, radius=float(self.fillet_radius.value())
            )
        except Hk3dError as exc:
            # Un redondeo imposible (radio grande, líneas colineales) avisa en la
            # barra de estado en vez de escapar al bucle de eventos de Qt.
            self.status_label.setText("redondeo no aplicado: %s" % exc)
            return None
        if arco_id is not None:
            self.solve()
        return arco_id

    def add_fillet(self, line_a_id, line_b_id, radius=None):
        """Redondeo de la esquina entre dos líneas (M13, S2).

        Crea los puntos de tangencia y el centro, agrega la `Arc` (centro →
        tangentes), recorta las dos líneas hasta los puntos de tangencia y suma
        las restricciones `radius` y `tangent` (arco-línea). Devuelve el id del
        arco; lanza `Hk3dError` si la esquina no admite ese radio.
        """
        from ..sketch.fillet import fillet_corner

        self._require_sketch()
        radio = float(self.fillet_radius.value() if radius is None else radius)
        puntos = self.display_points()
        lineas = [e for e in self.sketch.entities if isinstance(e, Line)]
        linea_a = next((e for e in lineas if str(e.id) == str(line_a_id)), None)
        linea_b = next((e for e in lineas if str(e.id) == str(line_b_id)), None)
        if linea_a is None or linea_b is None:
            raise Hk3dError(
                "el redondeo necesita dos líneas del croquis (%r, %r)" % (line_a_id, line_b_id)
            )
        resultado = fillet_corner(puntos, linea_a, linea_b, radio)
        centro_id = self.add_point(resultado["center"][0], resultado["center"][1])
        tangente_a = self.add_point(resultado["tangent_a"][0], resultado["tangent_a"][1])
        tangente_b = self.add_point(resultado["tangent_b"][0], resultado["tangent_b"][1])
        # El arco se orienta CCW de start a end: se elige el orden que barre el
        # ángulo corto (el interior de la esquina), que es el que dibuja el
        # redondeo.
        cx, cy = resultado["center"]
        ax, ay = resultado["tangent_a"]
        bx, by = resultado["tangent_b"]
        cruz = (ax - cx) * (by - cy) - (ay - cy) * (bx - cx)
        if cruz < 0.0:
            arco_id = self.add_arc(centro_id, tangente_b, tangente_a)
        else:
            arco_id = self.add_arc(centro_id, tangente_a, tangente_b)
        for linea, tangente in ((linea_a, tangente_a), (linea_b, tangente_b)):
            if str(linea.p1) == str(resultado["vertex_id"]):
                linea.p1 = str(tangente)
            else:
                linea.p2 = str(tangente)
        self.add_constraint(
            {"id": self._next_constraint_id(), "type": "radius", "entity": str(arco_id),
             "value": float(radio)}
        )
        self.add_constraint(
            {"id": self._next_constraint_id(), "type": "tangent",
             "entities": [str(arco_id), str(linea_a.id)]}
        )
        self.add_constraint(
            {"id": self._next_constraint_id(), "type": "tangent",
             "entities": [str(arco_id), str(linea_b.id)]}
        )
        self._fillet_lines = []
        self._refresh()
        return arco_id

    def _next_constraint_id(self):
        existentes = set(str(c.get("id", "")) for c in self.sketch.constraints)
        indice = 1
        while ("c%d" % indice) in existentes:
            indice += 1
        return "c%d" % indice

    def _add_entity(self, entity):
        self._require_sketch()
        point_ids = set(str(point.id) for point in self.sketch.points)
        for pid in entity.point_ids():
            if str(pid) not in point_ids:
                raise Hk3dError(
                    "la entidad '%s' referencia un punto inexistente: %s"
                    % (entity.id, pid)
                )
        self.sketch.entities.append(entity)
        self._refresh()
        return entity.id

    # ------------------------------------------------------ restricciones --

    @QtCore.Slot(str, str)
    def add_coincident(self, p1, p2):
        """Coincidencia entre dos puntos (2 ecuaciones) y devuelve su id."""
        return self._add_constraint("coincident", points=[str(p1), str(p2)])

    @QtCore.Slot(str, str)
    def add_horizontal(self, p1, p2):
        """Segmento horizontal entre dos puntos y devuelve su id."""
        return self._add_constraint("horizontal", points=[str(p1), str(p2)])

    @QtCore.Slot(str, str)
    def add_vertical(self, p1, p2):
        """Segmento vertical entre dos puntos y devuelve su id."""
        return self._add_constraint("vertical", points=[str(p1), str(p2)])

    @QtCore.Slot(str, str, object)
    def add_distance(self, p1, p2, value):
        """Distancia entre dos puntos (`value`: número, dimensión o expresión)."""
        resolved = self._value_spec(value)
        if isinstance(resolved, str) and resolved in (self.doc.parameters or {}):
            # igual que `beam_sketch`: la dimensión de la feature se llama como
            # el parámetro del documento que la define (`B="B"`, `H="H"`)
            self.dimensions.setdefault(resolved, resolved)
        return self._add_constraint(
            "distance", points=[str(p1), str(p2)], value=resolved
        )

    @QtCore.Slot(str, str)
    def add_parallel(self, e1, e2):
        """Rectas paralelas (dos líneas) y devuelve su id."""
        return self._add_constraint("parallel", entities=[str(e1), str(e2)])

    @QtCore.Slot(str, str)
    def add_perpendicular(self, e1, e2):
        """Rectas perpendiculares (dos líneas) y devuelve su id."""
        return self._add_constraint("perpendicular", entities=[str(e1), str(e2)])

    @QtCore.Slot(str, str)
    def add_tangent(self, e1, e2):
        """Tangencia entre línea y curva (o dos curvas) y devuelve su id."""
        return self._add_constraint("tangent", entities=[str(e1), str(e2)])

    @QtCore.Slot(str, str, object)
    def add_angle(self, e1, e2, value):
        """Ángulo entre dos líneas en grados (`value`: número, dimensión o expresión)."""
        return self._add_constraint(
            "angle", entities=[str(e1), str(e2)], value=self._value_spec(value)
        )

    @QtCore.Slot(str, object)
    def add_radius(self, entity, value):
        """Radio de un círculo o arco (`value`: número, dimensión o expresión)."""
        return self._add_constraint(
            "radius", entity=str(entity), value=self._value_spec(value)
        )

    @QtCore.Slot(str, str)
    def add_equal(self, e1, e2):
        """Igualdad de largos (dos líneas) o de radios (dos curvas) y devuelve su id."""
        return self._add_constraint("equal", entities=[str(e1), str(e2)])

    @QtCore.Slot(str, str, str)
    def add_symmetric(self, p1, p2, axis):
        """Puntos simétricos respecto de la línea `axis` y devuelve su id."""
        return self._add_constraint(
            "symmetric", points=[str(p1), str(p2)], axis=str(axis)
        )

    @QtCore.Slot(object)
    def add_constraint(self, spec):
        """Agrega un dict de restricción (`hk3d/sketch/solver.py`) y devuelve su id."""
        self._require_sketch()
        if not isinstance(spec, dict):
            raise Hk3dError("restricción inválida (se esperaba dict): %r" % (spec,))
        ctype = spec.get("type")
        if ctype not in CONSTRAINT_TYPES:
            raise Hk3dError(
                "tipo de restricción desconocido: %r (soportados: %s)"
                % (ctype, ", ".join(CONSTRAINT_TYPES))
            )
        item = dict(spec)
        cid = item.get("id")
        if cid in (None, ""):
            cid = self._next_constraint_id()
        item["id"] = str(cid)
        self._check_constraint_refs(item)
        self.sketch.constraints.append(item)
        self._refresh()
        return item["id"]

    def _add_constraint(self, ctype, **fields):
        """Arma `{"id", "type", ...fields}` con el siguiente id y lo agrega."""
        self._require_sketch()
        cid = self._next_constraint_id()
        spec = {"id": cid, "type": ctype}
        spec.update(fields)
        self._check_constraint_refs(spec)
        self.sketch.constraints.append(spec)
        self._refresh()
        return cid

    def _check_constraint_refs(self, spec):
        """Verifica que los puntos/entidades referenciados existan en el croquis."""
        point_ids = set(str(point.id) for point in self.sketch.points)
        entity_ids = set(str(entity.id) for entity in self.sketch.entities)
        for pid in _point_refs(spec):
            if pid not in point_ids:
                raise Hk3dError(
                    "la restricción '%s' referencia un punto inexistente: %s"
                    % (spec.get("id"), pid)
                )
        for eid in _entity_refs(spec):
            if eid not in entity_ids:
                raise Hk3dError(
                    "la restricción '%s' referencia una entidad inexistente: %s"
                    % (spec.get("id"), eid)
                )

    def _value_spec(self, value):
        """Normaliza el `value` de una restricción: float, dimensión o expresión."""
        if isinstance(value, bool):
            raise Hk3dError("valor de restricción inválido (bool): %r" % (value,))
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip()
        if not text:
            raise Hk3dError("valor de restricción vacío")
        return text

    # ---------------------------------------------------------- solver ----

    @property
    def converged(self):
        """`True` si el último `solve()` convergió."""
        return bool(self._result is not None and self._result.converged)

    @property
    def has_conflict(self):
        """`True` si el último `solve()` dejó el croquis en conflicto."""
        return bool(self._result is not None and not self._result.converged)

    @property
    def dof(self):
        """Grados de libertad del último `solve()` (`None` si no se resolvió)."""
        return None if self._result is None else int(self._result.dof)

    @property
    def residual_norm(self):
        """Norma L2 del residuo del último `solve()` (`None` si no se resolvió)."""
        return None if self._result is None else float(self._result.residual_norm)

    @property
    def conflicts(self):
        """Ids de las restricciones violadas del último `solve()`."""
        return [] if self._result is None else list(self._result.conflicts)

    @QtCore.Slot()
    def solve(self):
        """Resuelve el croquis; solo si converge escribe la feature del documento.

        Devuelve el `SolveResult`. Emite `solved` al converger y
        `conflictDetected` cuando el croquis queda sobre-restringido o
        inconsistente (en ese caso la feature del documento no se toca).
        """
        sketch = self._require_sketch()
        result = solve(
            sketch,
            values=dict(self.dimensions),
            parameters=dict(self.doc.parameters or {}),
        )
        if not isinstance(result, SolveResult):  # pragma: no cover  (contrato del solver)
            raise Hk3dError("el solver devolvió un resultado inesperado: %r" % (result,))
        self._result = result
        if result.converged:
            self._commit()
            self._refresh()
            self.solved.emit(result)
        else:
            self._refresh()
            self.conflictDetected.emit(result)
        return result

    def _commit(self):
        """Escribe `sketch.to_dict()` + dimensiones en los `params` de la feature."""
        feature = self.doc.features.get(self.feature_id)
        if feature is None:
            return
        feature.params = self.sketch_params()

    # ---------------------------------------------------------- estado ----

    def solver_report(self):
        """Estado del solver como dict serializable (sin resultado: valores `None`)."""
        result = self._result
        if result is None:
            return {
                "converged": None,
                "dof": None,
                "residual_norm": None,
                "conflicts": [],
                "iterations": 0,
                "message": "",
            }
        return {
            "converged": bool(result.converged),
            "dof": int(result.dof),
            "residual_norm": float(result.residual_norm),
            "conflicts": list(result.conflicts),
            "iterations": int(result.iterations),
            "message": str(result.message),
        }

    def status_text(self):
        """Texto de estado del panel (español): solver, dof y conflictos."""
        if self.sketch is None:
            return "sin croquis"
        if self._result is None:
            return "croquis abierto · %d puntos · %d entidades · %d restricciones" % (
                len(self.sketch.points),
                len(self.sketch.entities),
                len(self.sketch.constraints),
            )
        if self._result.converged:
            return "convergido · dof %d · |r| %.3g" % (
                self._result.dof,
                self._result.residual_norm,
            )
        return "conflicto: %s · dof %d · |r| %.3g" % (
            ", ".join(self._result.conflicts) or "sin id",
            self._result.dof,
            self._result.residual_norm,
        )

    def report_text(self):
        """Reporte del solver en varias líneas para la etiqueta del panel."""
        report = self.solver_report()
        return (
            "converged: %s\n"
            "dof: %s\n"
            "residual_norm: %s\n"
            "conflicts: %s"
            % (
                "—" if report["converged"] is None else report["converged"],
                "—" if report["dof"] is None else report["dof"],
                "—" if report["residual_norm"] is None else "%.3g" % report["residual_norm"],
                ", ".join(report["conflicts"]) or "—",
            )
        )
