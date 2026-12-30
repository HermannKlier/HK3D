# -*- coding: utf-8 -*-
"""Aplicación desktop de HK3D (M4: S1, S7 y base de S8).

`MainWindow` (QMainWindow) integra los paneles de M4 sobre un `Document` de
`hk3d/core/serialize.py`:

- **viewport** (`hk3d/ui/viewport.py::ViewportWidget`, atributo `viewport_widget`
  y alias `viewport` de la instancia `Viewport`);
- **timeline** (`hk3d/ui/timeline.py::Timeline`) con scrub por estado;
- **inspector** (`hk3d/ui/inspector.py::Inspector`) de parámetros;
- **panel de croquis** (`hk3d/ui/sketcher.py::SketchPanel`);
- **árbol de documento** (`DocumentTree`, subclase de `QTreeWidget`):
  `Documento → features (topo_order) → Ref (inputs)`, sincronizado con la
  timeline.

Entrypoint ejecutable:

    python -m hk3d.ui.app <doc.hk3d>

Carga el documento con `hk3d.core.serialize.load`, construye `MainWindow` y
muestra la ventana. Con `QT_QPA_PLATFORM=offscreen` (o `--smoke` /
`--close-ms=N` / `HK3D_UI_CLOSE_MS=N`) programa el cierre a los ~200 ms y
termina con código 0 (smoke de S1).

Acciones públicas (`QAction`, disparables con `.trigger()` en offscreen; base
del flujo de armado de S8):

- `action_new_document` → `new_document()`: documento vacío nuevo.
- `action_new_sketch` → `new_sketch()`: agrega una feature `"sketch"` vacía y
  entra en ella en `sketch_panel` (id en `active_sketch_id`).
- `action_draw_rectangle` → `draw_rectangle()`: dibuja el rectángulo
  25.4×25.4 (o `B`×`H` si el documento ya los define; ver `rectangle_width` y
  `rectangle_height`) con `SketchPanel.draw_rectangle`.
- `action_add_coincident` → `add_coincident()`: agrega la siguiente
  coincidencia del rectángulo (`p1-p2`, `p3-p4`, `p5-p6`, `p7-p0`).
- `action_add_horizontal` → `add_horizontal()`: siguiente horizontal
  (`p0-p1`, `p4-p5`).
- `action_add_vertical` → `add_vertical()`: siguiente vertical
  (`p2-p3`, `p6-p7`).
- `action_add_distance` → `add_distance()`: siguiente distancia (`p0-p1 = "B"`,
  `p2-p3 = "H"`); si `B`/`H` no existen aún en `Document.parameters`, los define
  con las dimensiones del rectángulo para que la restricción resuelva.
- `action_add_rectangle_constraints`: agrega las 10 restricciones de una vez.
- `action_solve_sketch` → `solve_sketch()`: resuelve el croquis y commitea.
- `action_add_extrude` → `add_extrude()`: agrega `"extrude"` del croquis activo
  con profundidad `extrude_depth` (por defecto `"L"` si existe, si no 254 mm) y
  recomputa.
- `action_export_step` → `export_step()`: exporta el último cuerpo a STEP
  (ruta en `step_path`, o un temporal si es `None`) y devuelve la ruta.

Depende de: `hk3d/core/{errors,graph,model,serialize,topo_id}.py`,
`hk3d/features/*` (registro), `hk3d/kernel/{occ,step}.py`,
`hk3d/ui/{viewport,timeline,inspector,sketcher}.py` y PySide6.
"""

import os
import sys
import tempfile

from PySide6 import QtCore, QtGui, QtWidgets

import hk3d.features  # noqa: F401  (registra croquis y las 9 features del grafo)
from ..core.errors import BrokenReference, Hk3dError
from ..core.graph import recompute, topo_order
from ..core.model import Document, Feature
from ..core.serialize import load
from ..core.topo_id import Ref
from ..features.base import BODY_TOPO_ID, document_topo, is_geometry
from ..kernel.occ import OccBackend

#: Planos de croquis disponibles (origen, normal y eje X local).
PLANOS = {
    "XY": {"name": "XY", "origin": [0.0, 0.0, 0.0], "normal": [0.0, 0.0, 1.0], "x_axis": [1.0, 0.0, 0.0]},
    "XZ": {"name": "XZ", "origin": [0.0, 0.0, 0.0], "normal": [0.0, 1.0, 0.0], "x_axis": [1.0, 0.0, 0.0]},
    "YZ": {"name": "YZ", "origin": [0.0, 0.0, 0.0], "normal": [1.0, 0.0, 0.0], "x_axis": [0.0, 1.0, 0.0]},
}
from ..kernel.step import export_step as export_step_file
from .inspector import Inspector
from .sketcher import SketchPanel
from .timeline import Timeline
from .viewport import ViewportWidget

__all__ = [
    "COINCIDENT_SEQUENCE",
    "DEFAULT_RECTANGLE_SIZE",
    "DEFAULT_EXTRUDE_DEPTH",
    "DISTANCE_SEQUENCE",
    "DocumentTree",
    "HORIZONTAL_SEQUENCE",
    "MainWindow",
    "VERTICAL_SEQUENCE",
    "main",
]

#: Lado por defecto del rectángulo del croquis de la viga M3 (mm).
DEFAULT_RECTANGLE_SIZE = 25.4
#: Profundidad por defecto del extrude de la viga M3 (mm).
DEFAULT_EXTRUDE_DEPTH = 254.0

#: Secuencias que recorren las acciones del rectángulo (mismo orden que la viga M3).
COINCIDENT_SEQUENCE = (("p1", "p2"), ("p3", "p4"), ("p5", "p6"), ("p7", "p0"))
HORIZONTAL_SEQUENCE = (("p0", "p1"), ("p4", "p5"))
VERTICAL_SEQUENCE = (("p2", "p3"), ("p6", "p7"))
DISTANCE_SEQUENCE = (("p0", "p1", "B"), ("p2", "p3", "H"))


def _clone_features(doc, order, count):
    """Copia de `doc` con las primeras `count` features de `order` (sin mutar `doc`)."""
    copy = Document(
        name=doc.name,
        parameters=dict(doc.parameters),
        id=doc.id,
        version=doc.version,
    )
    for fid in order[:count]:
        copy.add_feature(Feature.from_dict(doc.features[fid].to_dict()))
    return copy


# ================================================================ árbol ====


class DocumentTree(QtWidgets.QTreeWidget):
    """Árbol `Documento → features (topo_order) → Ref (inputs)` (S7).

    - `items()` devuelve exactamente `topo_order(doc)` (ids de features);
    - seleccionar una feature expone sus `inputs` en `selected_inputs()`
      (`Ref` con `kind` y `topo_id`) y emite `featureSelected(fid)`;
    - seleccionar una `Ref` la resuelve por `TopoId.resolve` (`select_ref`),
      guarda la sub-forma en `last_resolved_shape` y emite `refResolved(ref)`;
    - una `Ref` rota se marca con `BrokenReference` en el nodo, se lista en
      `broken_refs()` y al seleccionarla emite `referenceBroken(exc)`;
    - `set_position(k)` (sincronizado con `Timeline`) marca como «fuera de la
      posición» las features posteriores a `k`;
    - si se pasa `viewport`, tras resolver una `Ref` se llama a
      `viewport.highlight_ref(ref, shape)` cuando el viewport lo expone.
    """

    #: Emitida con el `feature_id` seleccionado.
    featureSelected = QtCore.Signal(object)
    #: Emitida con la `Ref` seleccionada.
    refSelected = QtCore.Signal(object)
    #: Emitida con la `Ref` cuando resolvió a una sub-forma.
    refResolved = QtCore.Signal(object)
    #: Emitida con el `BrokenReference` cuando la `Ref` seleccionada está rota.
    referenceBroken = QtCore.Signal(object)

    def __init__(self, document=None, kernel=None, viewport=None, parent=None):
        super().__init__(parent)
        if document is None:
            document = Document(name="documento vacío")
        if kernel is None:
            kernel = OccBackend()
        self.document = document
        self.kernel = kernel
        self.viewport = viewport
        self.position = None
        self.selected_feature_id = None
        self.selected_ref = None
        self.last_resolved_shape = None
        self.last_resolve_error = None
        self._order = []
        self._items = {}
        self._results = {}
        self._report_broken = []
        self._fatal = None
        self._broken_refs = []
        self._broken_map = {}
        self._evaluated = False

        self.setColumnCount(2)
        self.setHeaderLabels(["Elemento", "Detalle"])
        self.currentItemChanged.connect(self._on_current_changed)
        self.refresh()

    # --------------------------------------------------------- consultas ---

    def items(self):
        """`feature_id` de las features en orden de `topo_order(doc)`."""
        return list(self._order)

    def feature_item(self, feature_id):
        """`QTreeWidgetItem` de la feature `feature_id`, o `None`."""
        return self._items.get(str(feature_id))

    def selected_inputs(self):
        """`inputs` (`Ref`) de la feature seleccionada, o `[]`."""
        fid = self.selected_feature_id
        feature = self.document.features.get(fid) if fid is not None else None
        if feature is None:
            return []
        return list(getattr(feature, "inputs", None) or [])

    def broken_refs(self):
        """Lista de dicts `{feature_id, source_feature_id, topo_id, kind, message}`."""
        return [dict(entry) for entry in self._broken_refs]

    def is_reference_broken(self, ref):
        """`True` si `ref` está marcada como rota en el árbol."""
        return self._ref_key(ref) in self._broken_map

    def error_text(self):
        """Mensaje de la última referencia rota o error de recompute."""
        return "; ".join(entry["message"] for entry in self._broken_refs)

    # ------------------------------------------------------------ estado ---

    def set_document(self, document, kernel=None, viewport=None):
        """Cambia el documento mostrado y reconstruye el árbol."""
        self.document = document
        if kernel is not None:
            self.kernel = kernel
        if viewport is not None:
            self.viewport = viewport
        self.selected_feature_id = None
        self.selected_ref = None
        self.last_resolved_shape = None
        self.last_resolve_error = None
        self.position = None
        self.refresh()
        return document

    def refresh(self):
        """Recomputa el estado (refs rotas) y reconstruye el árbol."""
        self._evaluate()
        order = topo_order(self.document)
        self._order = list(order)
        if self.position is None:
            self.position = len(order)
        self.position = max(0, min(int(self.position), len(order)))
        self._broken_refs = []
        self._broken_map = {}

        previous_feature = self.selected_feature_id
        self.blockSignals(True)
        self.clear()
        root = QtWidgets.QTreeWidgetItem(
            ["Documento: %s" % self.document.name, "%d features" % len(order)]
        )
        root.setData(0, QtCore.Qt.UserRole, {"type": "document"})
        self.addTopLevelItem(root)
        self._items = {}
        for index, fid in enumerate(order):
            feature = self.document.features[fid]
            item = QtWidgets.QTreeWidgetItem(
                [str(feature.name), "%s · %s" % (feature.type, fid)]
            )
            item.setData(
                0, QtCore.Qt.UserRole, {"type": "feature", "feature_id": fid}
            )
            if index >= self.position:
                item.setText(1, item.text(1) + " · fuera de la posición")
            root.addChild(item)
            self._items[fid] = item
            for ref in list(getattr(feature, "inputs", None) or []):
                message = self._check_ref(fid, ref)
                source_id = getattr(ref, "feature_id", None)
                topo_id = getattr(ref, "topo_id", None)
                kind = getattr(ref, "kind", "face")
                if message:
                    info = {
                        "feature_id": fid,
                        "source_feature_id": source_id,
                        "topo_id": topo_id,
                        "kind": kind,
                        "message": message,
                    }
                    self._broken_refs.append(info)
                    self._broken_map[self._ref_key(ref)] = message
                    child = QtWidgets.QTreeWidgetItem(
                        ["Ref %s" % kind, "%s · BrokenReference" % (topo_id,)]
                    )
                    child.setToolTip(0, message)
                    child.setToolTip(1, message)
                    brush = QtGui.QBrush(QtGui.QColor(176, 0, 32))
                    child.setForeground(0, brush)
                    child.setForeground(1, brush)
                else:
                    child = QtWidgets.QTreeWidgetItem(
                        ["Ref %s" % kind, str(topo_id)]
                    )
                    child.setToolTip(
                        0,
                        "feature_id=%s topo_id=%s kind=%s"
                        % (source_id, topo_id, kind),
                    )
                child.setData(
                    0,
                    QtCore.Qt.UserRole,
                    {"type": "ref", "feature_id": fid, "ref": ref},
                )
                item.addChild(child)
        root.setExpanded(True)
        self.blockSignals(False)

        self.selected_feature_id = None
        if previous_feature in self._items:
            item = self._items[previous_feature]
            self.blockSignals(True)
            self.setCurrentItem(item)
            self.blockSignals(False)
            self._apply_selection(item, emit=False)
        return None

    @QtCore.Slot(int)
    def set_position(self, k):
        """Marca como activas solo las primeras `k` features (sync con la timeline)."""
        count = len(self._order)
        self.position = max(0, min(int(k), count))
        for index, fid in enumerate(self._order):
            item = self._items.get(fid)
            if item is None:
                continue
            feature = self.document.features.get(fid)
            detail = "%s · %s" % (
                getattr(feature, "type", ""),
                fid,
            )
            if index >= self.position:
                detail += " · fuera de la posición"
            item.setText(1, detail)
        return self.position

    # -------------------------------------------------------- evaluación ---

    def _evaluate(self):
        """Recomputa el documento (sin tocar features) y guarda resultados/errores."""
        self._results = {}
        self._report_broken = []
        self._fatal = None
        self._evaluated = True
        try:
            report = recompute(self.document, self.kernel, raise_broken=False)
        except Hk3dError as exc:
            self._fatal = exc
            self._results = self._prefix_results()
        else:
            self._results = dict((fid, report[fid]) for fid in report)
            self._report_broken = list(getattr(report, "broken_refs", None) or [])

    def _prefix_results(self):
        """Resultados feature a feature (prefijos en orden topo) si el recompute falló."""
        results = {}
        order = topo_order(self.document)
        for index in range(1, len(order) + 1):
            prefix = _clone_features(self.document, order, index)
            try:
                report = recompute(prefix, self.kernel, raise_broken=False)
            except Hk3dError:
                continue
            for fid in report:
                if fid not in results and report[fid] is not None:
                    results[fid] = report[fid]
        return results

    # ------------------------------------------------------- resolución ---

    def _ref_key(self, ref):
        return (
            str(getattr(ref, "feature_id", None)),
            str(getattr(ref, "topo_id", None)),
            str(getattr(ref, "kind", "face")),
        )

    def resolve(self, ref):
        """Sub-forma física de `ref` vía `TopoId.resolve` (lanza `BrokenReference`).

        Un `Ref` a un croquis (resultado no geométrico, p. ej. `topo_id="profile"`)
        devuelve el perfil (lista de puntos) por ser una entrada simbólica válida;
        una `Ref` al cuerpo completo (`topo_id="body"`) devuelve la forma entera.
        """
        source_id = getattr(ref, "feature_id", None)
        topo_id = getattr(ref, "topo_id", None)
        kind = getattr(ref, "kind", "face")
        if not self._evaluated:
            self._evaluate()
        if source_id not in self.document.features:
            raise BrokenReference(source_id, topo_id, kind=kind, reason="not_found")
        result = self._results.get(source_id)
        shape = getattr(result, "shape", None) if result is not None else None
        if shape is None:
            raise BrokenReference(source_id, topo_id, kind=kind, reason="not_found")
        if not is_geometry(shape):
            return shape
        if topo_id == BODY_TOPO_ID:
            return shape
        feature = self.document.features[source_id]
        topo = document_topo(self.document)
        topo.register(shape, source_id, operation=getattr(feature, "type", "body"))
        return topo.resolve(source_id, topo_id)

    def _check_ref(self, owner_fid, ref):
        """Mensaje de error de `ref` (``"BrokenReference..."``), o `None` si resuelve."""
        source_id = getattr(ref, "feature_id", None)
        topo_id = getattr(ref, "topo_id", None)
        kind = getattr(ref, "kind", "face")
        if source_id not in self.document.features:
            return (
                "BrokenReference: feature_id=%s topo_id=%s kind=%s reason=not_found"
                % (source_id, topo_id, kind)
            )
        for entry in self._report_broken:
            if (
                entry.get("feature_id") == source_id
                and entry.get("topo_id") == topo_id
            ):
                return (
                    "BrokenReference: feature_id=%s topo_id=%s kind=%s reason=%s"
                    % (
                        source_id,
                        topo_id,
                        entry.get("kind", kind),
                        entry.get("reason", "not_found"),
                    )
                )
        if self._fatal is not None:
            exc = self._fatal
            if (
                getattr(exc, "feature_id", None) == source_id
                and getattr(exc, "topo_id", None) == topo_id
            ):
                if isinstance(exc, BrokenReference):
                    return "BrokenReference: %s" % exc
                return str(exc)
        try:
            self.resolve(ref)
        except BrokenReference as exc:
            return "BrokenReference: %s" % exc
        except Hk3dError as exc:
            return str(exc)
        return None

    # ------------------------------------------------------- selección ---

    def _matching_item(self, ref):
        target = self._ref_key(ref)
        for item in self._items.values():
            for index in range(item.childCount()):
                child = item.child(index)
                data = child.data(0, QtCore.Qt.UserRole) or {}
                if data.get("type") == "ref":
                    candidate = data.get("ref")
                    if self._ref_key(candidate) == target:
                        return child
        return None

    def select_feature(self, feature_id, emit=True):
        """Selecciona la feature `feature_id` y expone sus `inputs`."""
        feature_id = None if feature_id is None else str(feature_id)
        item = self._items.get(feature_id)
        if item is None:
            return None
        self.blockSignals(True)
        self.setCurrentItem(item)
        self.blockSignals(False)
        self._apply_selection(item, emit=emit)
        return feature_id

    def select_ref(self, ref, emit=True):
        """Selecciona la `Ref` `ref` y la resuelve (`last_resolved_shape`)."""
        child = self._matching_item(ref)
        if child is not None:
            self.blockSignals(True)
            self.setCurrentItem(child)
            self.blockSignals(False)
            self._apply_selection(child, emit=emit)
            return self.last_resolved_shape
        self.selected_ref = ref
        message = self._broken_map.get(self._ref_key(ref))
        if message:
            exc = BrokenReference(
                getattr(ref, "feature_id", None),
                getattr(ref, "topo_id", None),
                kind=getattr(ref, "kind", "face"),
                reason="not_found",
            )
            self.last_resolved_shape = None
            self.last_resolve_error = message
            if emit:
                self.referenceBroken.emit(exc)
            return None
        try:
            shape = self.resolve(ref)
        except BrokenReference as exc:
            self.last_resolved_shape = None
            self.last_resolve_error = "BrokenReference: %s" % exc
            if emit:
                self.referenceBroken.emit(exc)
            return None
        self.last_resolved_shape = shape
        self.last_resolve_error = None
        if emit:
            self.refResolved.emit(ref)
        return shape

    def _apply_selection(self, item, emit=True):
        data = item.data(0, QtCore.Qt.UserRole) or {}
        kind = data.get("type")
        if kind == "feature":
            fid = data.get("feature_id")
            self.selected_feature_id = fid
            self.selected_ref = None
            self.last_resolved_shape = None
            self.last_resolve_error = None
            item.setExpanded(True)
            if emit:
                self.featureSelected.emit(fid)
            return
        if kind == "ref":
            owner = data.get("feature_id")
            ref = data.get("ref")
            self.selected_feature_id = owner
            self.selected_ref = ref
            if emit:
                self.refSelected.emit(ref)
            message = self._broken_map.get(self._ref_key(ref))
            if message:
                self.last_resolved_shape = None
                self.last_resolve_error = message
                if emit:
                    try:
                        self.resolve(ref)
                    except BrokenReference as exc:
                        self.referenceBroken.emit(exc)
                return
            try:
                shape = self.resolve(ref)
            except BrokenReference as exc:
                self.last_resolved_shape = None
                self.last_resolve_error = "BrokenReference: %s" % exc
                if emit:
                    self.referenceBroken.emit(exc)
                return
            self.last_resolved_shape = shape
            self.last_resolve_error = None
            if self.viewport is not None:
                highlight = getattr(self.viewport, "highlight_ref", None)
                if callable(highlight):
                    highlight(ref, shape)
            if emit:
                self.refResolved.emit(ref)

    def _on_current_changed(self, current, _previous):
        if current is None:
            return
        self._apply_selection(current, emit=True)


# ========================================================== MainWindow ====


class MainWindow(QtWidgets.QMainWindow):
    """Ventana principal de HK3D (ver docstring del módulo)."""

    def __init__(self, document=None, kernel=None, parent=None):
        super().__init__(parent)
        if document is None:
            document = Document(name="documento vacío")
        if kernel is None:
            kernel = OccBackend()
        self.document = document
        self.kernel = kernel
        self._syncing = False
        self._sketch_cursors = {}
        self.active_sketch_id = None
        self.plane_pick_mode = False
        self.rectangle_width = None
        self.rectangle_height = None
        self.extrude_depth = None
        self.step_path = None
        self.last_step_path = None

        self.setWindowTitle("HK3D — %s" % document.name)
        self._build_panels()
        self._build_actions()
        self._connect_signals()
        self._reset_sketch_cursors()
        self._bind_document()
        self.set_document(document, kernel)

    # ---------------------------------------------------------- montaje ---

    def _build_panels(self):
        central = QtWidgets.QWidget(self)
        layout = QtWidgets.QVBoxLayout(central)
        layout.setContentsMargins(4, 4, 4, 4)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal, central)
        left = QtWidgets.QWidget(splitter)
        left_layout = QtWidgets.QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.tree = DocumentTree(self.document, self.kernel, parent=left)
        left_layout.addWidget(self.tree, 1)

        self.timeline = Timeline(self.document, self.kernel, left)
        left_layout.addWidget(self.timeline, 1)

        self.sketch_panel = SketchPanel(self.document, parent=left)
        left_layout.addWidget(self.sketch_panel, 6)
        splitter.addWidget(left)

        self.viewport_widget = ViewportWidget(
            self.document, self.kernel, parent=splitter
        )
        self.viewport = self.viewport_widget.viewport
        splitter.addWidget(self.viewport_widget)

        self.inspector = Inspector(self.document, self.kernel, parent=splitter)
        splitter.addWidget(self.inspector)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setStretchFactor(2, 1)
        self._splitter = splitter
        splitter.setSizes([380, 620, 260])

        layout.addWidget(splitter, 1)
        self.setCentralWidget(central)
        self.tree.set_document(
            self.document, self.kernel, viewport=self.viewport_widget.viewport
        )

    def _make_action(self, text, slot):
        action = QtGui.QAction(text, self)
        action.triggered.connect(lambda _checked=False, _slot=slot: _slot())
        return action

    def _build_actions(self):
        self.action_new_document = self._make_action("Nuevo documento", self.new_document)
        self.action_new_sketch = self._make_action("Nuevo croquis", self.new_sketch)
        self.action_new_sketch_xz = self._make_action(
            "Nuevo croquis en plano XZ", lambda: self.new_sketch("XZ")
        )
        self.action_new_sketch_yz = self._make_action(
            "Nuevo croquis en plano YZ", lambda: self.new_sketch("YZ")
        )
        self.action_new_sketch_plane = self._make_action(
            "Elegir plano de croquis (vista 3D)", self.start_plane_pick
        )
        self.action_new_guided = self._make_action(
            "Nuevo… (elegir tipo)", self.new_guided
        )
        self.action_sketch_focus = self._make_action(
            "Croquis grande", self.toggle_sketch_focus
        )
        self.action_sketch_on_face = self._make_action(
            "Nuevo croquis en la cara elegida", self.new_sketch_on_face
        )
        self.action_draw_rectangle = self._make_action(
            "Dibujar rectángulo", self.draw_rectangle
        )
        self.action_add_coincident = self._make_action(
            "Agregar coincidencia", self.add_coincident
        )
        self.action_add_horizontal = self._make_action(
            "Agregar horizontal", self.add_horizontal
        )
        self.action_add_vertical = self._make_action(
            "Agregar vertical", self.add_vertical
        )
        self.action_add_distance = self._make_action(
            "Agregar distancia", self.add_distance
        )
        self.action_add_rectangle_constraints = self._make_action(
            "Agregar restricciones del rectángulo", self.add_rectangle_constraints
        )
        self.action_solve_sketch = self._make_action(
            "Resolver croquis", self.solve_sketch
        )
        # Herramientas de dibujo libre (M9): setean la herramienta del mouse.
        self.action_tool_rectangle = self._make_action(
            "Rectángulo", lambda: self._pick_tool("rectangle")
        )
        self.action_tool_line = self._make_action(
            "Línea", lambda: self._pick_tool("line")
        )
        self.action_tool_polyline = self._make_action(
            "Polilínea", lambda: self._pick_tool("polyline")
        )
        self.action_tool_circle = self._make_action(
            "Círculo", lambda: self._pick_tool("circle")
        )
        self.action_tool_arc = self._make_action(
            "Arco", lambda: self._pick_tool("arc")
        )
        self.action_tool_point = self._make_action(
            "Punto", lambda: self._pick_tool("point")
        )
        self.action_tool_rect3 = self._make_action(
            "Rectángulo 3 puntos", lambda: self._pick_tool("rect3")
        )
        self.action_tool_polygon = self._make_action(
            "Polígono", lambda: self._pick_tool("polygon")
        )
        self.action_tool_slot = self._make_action(
            "Ranura", lambda: self._pick_tool("slot")
        )
        self.action_tool_spline = self._make_action(
            "Spline", lambda: self._pick_tool("spline")
        )
        self.action_tool_ellipse = self._make_action(
            "Elipse", lambda: self._pick_tool("ellipse")
        )
        self.action_tool_trim = self._make_action(
            "Recortar", lambda: self._pick_tool("trim")
        )
        self.action_tool_offset = self._make_action(
            "Desfase", lambda: self._pick_tool("offset")
        )
        self.action_tool_mirror = self._make_action(
            "Espejo", lambda: self._pick_tool("mirror")
        )
        self.action_close_polyline = self._make_action(
            "Cerrar polilínea", lambda: self.sketch_panel.close_polyline()
        )
        self.action_undo_last = self._make_action(
            "Deshacer último trazo", lambda: self.sketch_panel.undo_last()
        )
        self.action_tool_select = self._make_action(
            "Seleccionar", lambda: self._pick_tool("select")
        )
        self.action_delete_selected = self._make_action(
            "Borrar seleccionado", self._delete_selected_in_sketch
        )
        self.action_delete_selected.setShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Delete))
        self.action_add_extrude = self._make_action(
            "Agregar extrusión", self.add_extrude
        )
        self.action_export_step = self._make_action(
            "Exportar STEP", self.export_step
        )

        menubar = self.menuBar()
        doc_menu = menubar.addMenu("Documento")
        doc_menu.addAction(self.action_new_guided)
        doc_menu.addAction(self.action_new_document)
        doc_menu.addAction(self.action_new_sketch)
        doc_menu.addAction(self.action_new_sketch_xz)
        doc_menu.addAction(self.action_new_sketch_yz)
        doc_menu.addAction(self.action_new_sketch_plane)
        doc_menu.addAction(self.action_sketch_on_face)
        doc_menu.addSeparator()
        doc_menu.addAction(self.action_export_step)

        sketch_menu = menubar.addMenu("Croquis")
        tools_menu = sketch_menu.addMenu("Herramienta de dibujo")
        tools_menu.addAction(self.action_tool_select)
        tools_menu.addAction(self.action_tool_rectangle)
        tools_menu.addAction(self.action_tool_line)
        tools_menu.addAction(self.action_tool_polyline)
        tools_menu.addAction(self.action_tool_circle)
        tools_menu.addAction(self.action_tool_arc)
        tools_menu.addAction(self.action_tool_point)
        tools_menu.addAction(self.action_tool_rect3)
        tools_menu.addAction(self.action_tool_polygon)
        tools_menu.addAction(self.action_tool_slot)
        tools_menu.addAction(self.action_tool_spline)
        tools_menu.addAction(self.action_tool_ellipse)
        tools_menu.addSeparator()
        tools_menu.addAction(self.action_tool_trim)
        tools_menu.addAction(self.action_tool_offset)
        tools_menu.addAction(self.action_tool_mirror)
        tools_menu.addSeparator()
        tools_menu.addAction(self.action_close_polyline)
        tools_menu.addAction(self.action_undo_last)
        tools_menu.addAction(self.action_delete_selected)
        sketch_menu.addAction(self.action_draw_rectangle)
        sketch_menu.addSeparator()
        sketch_menu.addAction(self.action_add_coincident)
        sketch_menu.addAction(self.action_add_horizontal)
        sketch_menu.addAction(self.action_add_vertical)
        sketch_menu.addAction(self.action_add_distance)
        sketch_menu.addAction(self.action_add_rectangle_constraints)
        sketch_menu.addSeparator()
        sketch_menu.addAction(self.action_solve_sketch)
        sketch_menu.addSeparator()
        sketch_menu.addAction(self.action_new_sketch_plane)
        sketch_menu.addAction(self.action_sketch_focus)

        feature_menu = menubar.addMenu("Feature")
        feature_menu.addAction(self.action_add_extrude)

    def _connect_signals(self):
        self.timeline.positionChanged.connect(self._on_timeline_position)
        self.timeline.viewChanged.connect(self._on_timeline_view)
        self.timeline.featureSelected.connect(self._on_timeline_feature)
        self.tree.featureSelected.connect(self._on_tree_feature)
        self.inspector.documentChanged.connect(self._on_inspector_changed)
        self.inspector.errorReported.connect(self._on_inspector_error)
        self.sketch_panel.solved.connect(self._on_sketch_solved)
        self.sketch_panel.conflictDetected.connect(self._on_sketch_conflict)
        self.viewport_widget.refPicked.connect(self._on_ref_picked)
        self.viewport_widget.planePicked.connect(self._on_plane_picked)
        self.viewport_widget.viewChanged.connect(self._on_view_changed)
        self.viewport_widget.planeAligned.connect(self._on_plane_aligned)

    def _bind_document(self):
        self._reset_sketch_cursors()

    # -------------------------------------------------------- documento ---

    def set_document(self, document, kernel=None):
        """Carga `document` en todos los paneles y devuelve el documento."""
        self._syncing = True
        try:
            self.document = document
            if kernel is not None:
                self.kernel = kernel
            self.active_sketch_id = None
            self._reset_sketch_cursors()
            self._reset_sketch_panel()
            self.setWindowTitle("HK3D — %s" % document.name)
            self.tree.set_document(
                document, self.kernel, viewport=self.viewport_widget.viewport
            )
            self.timeline.set_document(document, self.kernel)
            self.inspector.set_document(document, self.kernel)
            self.tree.position = self.timeline.position
            self.tree.set_position(self.timeline.position)
            self.viewport_widget.set_document(
                self.timeline.view_document(), self.kernel
            )
            self.statusBar().showMessage(
                "documento cargado: %s (%d features)"
                % (document.name, len(document.features))
            )
        finally:
            self._syncing = False
        return document

    def _reset_sketch_panel(self):
        panel = self.sketch_panel
        panel.doc = self.document
        panel.feature_id = None
        panel.sketch = None
        panel.dimensions = {}
        panel.canvas.update()

    def _reset_sketch_cursors(self):
        self._sketch_cursors = {
            "coincident": 0,
            "horizontal": 0,
            "vertical": 0,
            "distance": 0,
        }

    def new_document(self):
        """Crea un documento vacío nuevo y lo carga en la ventana."""
        return self.set_document(Document(name="documento vacío"), self.kernel)

    # ------------------------------------------------------ timeline/tree ---

    def _feature_index(self, feature_id):
        order = topo_order(self.document)
        try:
            return order.index(feature_id)
        except ValueError:
            return None

    def _on_timeline_position(self, k):
        self.tree.set_position(k)
        self.statusBar().showMessage(
            "posición %d/%d" % (k, self.timeline.count())
        )

    def _on_timeline_view(self, view_document):
        self.viewport_widget.set_document(view_document, self.kernel)

    def _on_timeline_feature(self, feature_id):
        if self._syncing:
            return
        self._syncing = True
        try:
            self.tree.select_feature(feature_id)
            self.inspector.select_feature(feature_id)
            self._focus_sketch_if_needed(feature_id)
        finally:
            self._syncing = False

    def _on_tree_feature(self, feature_id):
        if self._syncing:
            return
        self._syncing = True
        try:
            self.timeline.select_feature(feature_id)
            self.inspector.select_feature(feature_id)
            index = self._feature_index(feature_id)
            if index is not None:
                self.timeline.set_position(index + 1)
            self._focus_sketch_if_needed(feature_id)
        finally:
            self._syncing = False

    def _focus_sketch_if_needed(self, feature_id):
        feature = self.document.features.get(feature_id)
        if feature is None or getattr(feature, "type", None) != "sketch":
            return
        self.active_sketch_id = feature_id
        try:
            self.sketch_panel.enter_sketch(feature_id)
        except Hk3dError:
            pass

    def _on_inspector_changed(self, _document):
        if self._syncing:
            return
        self._refresh_views()

    def _on_inspector_error(self, message):
        self.statusBar().showMessage(str(message))

    def _on_ref_picked(self, ref):
        self.selected_ref = ref
        self.statusBar().showMessage(
            "Ref %s · %s · %s"
            % (
                getattr(ref, "kind", ""),
                getattr(ref, "feature_id", ""),
                getattr(ref, "topo_id", ""),
            )
        )

    def _refresh_views(self, move_to_end=False):
        """Refresca timeline/árbol/inspector/viewport preservando la posición."""
        self._syncing = True
        try:
            self.tree.refresh()
            self.inspector.refresh()
            self.timeline.refresh()
            target = self.timeline.count() if move_to_end else self.timeline.position
            self.timeline.set_position(target)
        finally:
            self._syncing = False
        return self.document

    def set_document_parameter(self, name, expression):
        """Edita `Document.parameters[name]` por el mismo slot del inspector."""
        return self.inspector.apply_document_parameter(name, expression)

    def set_feature_parameter(self, feature_id, name, expression):
        """Edita un parámetro de la feature por el mismo slot del inspector."""
        return self.inspector.apply_feature_parameter(feature_id, name, expression)

    # ---------------------------------------------------------- croquis ---

    def _default_width(self):
        if self.rectangle_width is not None:
            return float(self.rectangle_width)
        value = self.document.parameters.get("B")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
        return DEFAULT_RECTANGLE_SIZE

    def _default_height(self):
        if self.rectangle_height is not None:
            return float(self.rectangle_height)
        value = self.document.parameters.get("H")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
        return DEFAULT_RECTANGLE_SIZE

    def set_sketch_focus(self, on=True):
        """Croquis grande: oculta árbol/timeline/viewport/inspector y agranda el lienzo."""
        self._sketch_focus = bool(on)
        for widget in (self.tree, self.timeline, self.viewport_widget, self.inspector):
            widget.setVisible(not self._sketch_focus)
        if self._sketch_focus:
            self.sketch_panel.setMinimumHeight(520)
        return self._sketch_focus

    def toggle_sketch_focus(self):
        """Alterna el modo croquis grande."""
        return self.set_sketch_focus(not getattr(self, "_sketch_focus", False))

    def new_guided(self):
        """Abre la pantalla de inicio (estilo Fusion) y crea según la tarjeta elegida."""
        from .start import StartDialog

        elegido = StartDialog.ask(self)
        if elegido is None:
            return None
        if elegido == "part":
            self.new_document()
        elif elegido == "example":
            self.load_example()
        return elegido

    def load_example(self):
        """Carga `ejemplos/viga_m3.hk3d` en la ventana."""
        from ..core.serialize import load

        raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        ruta = os.path.join(raiz, "ejemplos", "viga_m3.hk3d")
        if not os.path.exists(ruta):
            self.statusBar().showMessage("no se encontró el ejemplo: %s" % ruta)
            return None
        documento = load(ruta)
        self.set_document(documento, self.kernel)
        return documento

    def new_sketch_on_face(self, ref=None):
        """Croquis en el plano de la cara elegida en el viewport (estilo Fusion)."""
        from ..features.base import document_topo
        from ..kernel import shapes as _shapes

        objetivo = ref if ref is not None else getattr(self, "selected_ref", None)
        if objetivo is None:
            self.statusBar().showMessage("elegí una cara en el viewport y reintentá")
            return None
        topo = document_topo(self.document)
        try:
            cara = topo.resolve(objetivo.feature_id, objetivo.topo_id)
        except Exception as exc:  # BrokenReference u otro
            self.statusBar().showMessage("no se pudo resolver la cara: %s" % exc)
            return None
        normal = _shapes.face_normal(cara)
        if normal is None:
            self.statusBar().showMessage("la cara elegida no es plana")
            return None
        origen = list(_shapes.face_centroid(cara))
        x_axis = [1.0, 0.0, 0.0] if abs(normal[0]) < 0.9 else [0.0, 1.0, 0.0]
        plano = {
            "name": "Cara",
            "origin": origen,
            "normal": list(normal),
            "x_axis": x_axis,
        }
        feature = Feature(type="sketch", name="Croquis en cara", params={"plane": plano})
        self.document.add_feature(feature)
        self.active_sketch_id = feature.id
        self._reset_sketch_cursors()
        self._refresh_views(move_to_end=True)
        self.sketch_panel.enter_sketch(feature.id)
        self._orient_view_to_plane(plano)
        self.statusBar().showMessage("croquis en la cara: %s" % feature.id)
        return feature.id

    def _delete_selected_in_sketch(self):
        """Borra lo seleccionado en el croquis activo y resuelve (menú / Supr)."""
        panel = self.sketch_panel
        if panel.sketch is None:
            return None
        return panel.delete_selection()

    def start_plane_pick(self):
        """Modo elegir plano (M13, S3): muestra XY/XZ/YZ y espera un clic en la vista."""
        self.plane_pick_mode = True
        self.viewport_widget.viewport.set_plane_markers(True)
        self.viewport_widget._invalidate()
        self.statusBar().showMessage("Elegí un plano (XY, XZ, YZ) en la vista 3D")
        return self.plane_pick_mode

    def cancel_plane_pick(self):
        """Apaga el modo elegir plano y los cuadrantes del viewport."""
        self.plane_pick_mode = False
        self.viewport_widget.viewport.set_plane_markers(False)
        self.viewport_widget._invalidate()
        return self.plane_pick_mode

    @QtCore.Slot(str)
    def _on_plane_picked(self, name):
        """Clic en un cuadrante: crea el croquis y alinea la cámara con animación."""
        if not self.plane_pick_mode:
            return None
        self.cancel_plane_pick()
        origen = self.viewport.camera_state()
        feature_id = self.new_sketch(name)
        plano = PLANOS.get(str(name).upper(), PLANOS["XY"])
        self.viewport_widget.animate_from(
            origen, self.viewport.camera_target_plane(plano)
        )
        return feature_id

    @QtCore.Slot(str)
    def _on_plane_aligned(self, name):
        """Doble clic en un plano: alinea la vista sin crear croquis (M16)."""
        self.statusBar().showMessage(
            "vista alineada al plano %s — clic para crear el croquis" % name
        )
        return name

    @QtCore.Slot(str)
    def _on_view_changed(self, name):
        self.statusBar().showMessage("vista: %s" % name)

    def new_sketch(self, plane=None):
        """Agrega una feature `"sketch"` vacía (en el plano pedido), entra y devuelve su id."""
        params = {}
        if plane:
            params["plane"] = dict(PLANOS[str(plane).upper()])
        feature = Feature(
            type="sketch", name="Croquis %s" % (plane or "XY"), params=params
        )
        self.document.add_feature(feature)
        self.active_sketch_id = feature.id
        self._reset_sketch_cursors()
        self._refresh_views(move_to_end=True)
        self.sketch_panel.enter_sketch(feature.id)
        self._orient_view_to_plane(params.get("plane") or PLANOS["XY"])
        self.statusBar().showMessage("croquis nuevo: %s" % feature.id)
        return feature.id

    def _orient_view_to_plane(self, plano):
        """Deja la vista 3D mirando la cara del plano del croquis (no la oculta)."""
        self._sketch_focus = False
        self.viewport.set_plane_view(plano)
        self.viewport_widget.setVisible(True)
        self.viewport_widget._invalidate()
        return self.viewport._up

    def _pick_tool(self, name):
        """Elige una herramienta de croquis; crea el croquis si no hay uno abierto."""
        panel = self._require_active_sketch()
        panel.set_tool(name)
        return name

    def _require_active_sketch(self):
        fid = self.active_sketch_id
        if fid not in self.document.features:
            fid = self.new_sketch()
        if self.sketch_panel.feature_id != fid:
            self.sketch_panel.enter_sketch(fid)
        return self.sketch_panel

    def draw_rectangle(self, x0=0.0, y0=0.0, x1=None, y1=None):
        """Dibuja el rectángulo del croquis activo (por defecto 25.4×25.4 mm)."""
        panel = self._require_active_sketch()
        if x1 is None:
            x1 = self._default_width()
        if y1 is None:
            y1 = self._default_height()
        lines = panel.draw_rectangle(float(x0), float(y0), float(x1), float(y1))
        self.statusBar().showMessage(
            "rectángulo dibujado: %s" % ", ".join(lines)
        )
        return lines

    def _next_step(self, key, sequence, first, second):
        if first is None and second is None:
            index = self._sketch_cursors.get(key, 0)
            if index >= len(sequence):
                raise Hk3dError(
                    "la secuencia de %s del rectángulo ya está completa" % (key,)
                )
            self._sketch_cursors[key] = index + 1
            step = sequence[index]
            return step[:2]
        if first is None or second is None:
            raise Hk3dError("hay que pasar los dos puntos (o ninguno): %r, %r" % (first, second))
        return (str(first), str(second))

    def add_coincident(self, p1=None, p2=None):
        """Agrega una coincidencia entre dos puntos (por defecto, la siguiente)."""
        panel = self._require_active_sketch()
        first, second = self._next_step(
            "coincident", COINCIDENT_SEQUENCE, p1, p2
        )
        return panel.add_coincident(first, second)

    def add_horizontal(self, p1=None, p2=None):
        """Agrega una restricción horizontal (por defecto, la siguiente)."""
        panel = self._require_active_sketch()
        first, second = self._next_step(
            "horizontal", HORIZONTAL_SEQUENCE, p1, p2
        )
        return panel.add_horizontal(first, second)

    def add_vertical(self, p1=None, p2=None):
        """Agrega una restricción vertical (por defecto, la siguiente)."""
        panel = self._require_active_sketch()
        first, second = self._next_step("vertical", VERTICAL_SEQUENCE, p1, p2)
        return panel.add_vertical(first, second)

    def add_distance(self, p1=None, p2=None, value=None):
        """Agrega una restricción de distancia (por defecto, la siguiente B/H)."""
        panel = self._require_active_sketch()
        if p1 is None and p2 is None and value is None:
            index = self._sketch_cursors.get("distance", 0)
            if index >= len(DISTANCE_SEQUENCE):
                raise Hk3dError(
                    "la secuencia de distance del rectángulo ya está completa"
                )
            self._sketch_cursors["distance"] = index + 1
            p1, p2, value = DISTANCE_SEQUENCE[index]
        else:
            p1, p2 = self._next_step("distance", DISTANCE_SEQUENCE, p1, p2)
            if value is None:
                value = DEFAULT_RECTANGLE_SIZE
        added_param = False
        if isinstance(value, str) and value in ("B", "H"):
            if value not in self.document.parameters:
                default = (
                    self._default_width() if value == "B" else self._default_height()
                )
                self.document.parameters[value] = float(default)
                added_param = True
        constraint_id = panel.add_distance(p1, p2, value)
        if added_param:
            self._refresh_views()
        return constraint_id

    def add_rectangle_constraints(self):
        """Agrega las 10 restricciones del rectángulo de la viga (coincidencias,
        horizontales, verticales y distancias `B`/`H`) y devuelve sus ids."""
        ids = []
        for first, second in COINCIDENT_SEQUENCE:
            ids.append(
                self._require_active_sketch().add_coincident(first, second)
            )
        for first, second in HORIZONTAL_SEQUENCE:
            ids.append(self._require_active_sketch().add_horizontal(first, second))
        for first, second in VERTICAL_SEQUENCE:
            ids.append(self._require_active_sketch().add_vertical(first, second))
        for first, second, name in DISTANCE_SEQUENCE:
            ids.append(self.add_distance(first, second, name))
        self._sketch_cursors = {
            "coincident": len(COINCIDENT_SEQUENCE),
            "horizontal": len(HORIZONTAL_SEQUENCE),
            "vertical": len(VERTICAL_SEQUENCE),
            "distance": len(DISTANCE_SEQUENCE),
        }
        return ids

    def solve_sketch(self):
        """Resuelve el croquis activo (mismo slot que el botón del panel)."""
        panel = self._require_active_sketch()
        result = panel.solve()
        self.statusBar().showMessage(panel.status_text())
        return result

    def _on_sketch_solved(self, _result):
        self._refresh_views()

    def _on_sketch_conflict(self, _result):
        self.statusBar().showMessage(self.sketch_panel.status_text())

    # ---------------------------------------------------------- features ---

    def add_extrude(self, depth=None):
        """Agrega un `"extrude"` del croquis activo (254 mm por defecto) y recomputa."""
        if depth is None:
            depth = self.extrude_depth
        if depth is None:
            value = self.document.parameters.get("L")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                depth = "L"
            else:
                depth = DEFAULT_EXTRUDE_DEPTH
        inputs = []
        if self.active_sketch_id in self.document.features:
            inputs.append(Ref(self.active_sketch_id, "profile", "face"))
        else:
            order = topo_order(self.document)
            for fid in reversed(order):
                if self.document.features[fid].type != "sketch":
                    inputs.append(Ref(fid, BODY_TOPO_ID, "face"))
                    break
        feature = Feature(
            type="extrude",
            name="Extrusión",
            params={"depth": depth},
            inputs=inputs,
        )
        self.document.add_feature(feature)
        try:
            recompute(self.document, self.kernel)
        except Hk3dError:
            self.document.remove_feature(feature.id)
            raise
        self._refresh_views(move_to_end=True)
        self.statusBar().showMessage("extrusión agregada: %s" % feature.id)
        return feature.id

    def export_step(self, path=None):
        """Exporta el último cuerpo del documento a STEP y devuelve la ruta."""
        target = path if path is not None else self.step_path
        if not target:
            target = os.path.join(
                tempfile.gettempdir(), "hk3d-export.step"
            )
        report = recompute(self.document, self.kernel, raise_broken=False)
        shape = None
        for fid in reversed(topo_order(self.document)):
            result = report.get(fid)
            if result is not None and is_geometry(result.shape):
                shape = result.shape
                break
        if shape is None:
            raise Hk3dError("no hay geometría para exportar a STEP")
        export_step_file(shape, target, kernel=self.kernel)
        self.last_step_path = target
        self.statusBar().showMessage("STEP exportado: %s" % target)
        return target


# ============================================================ entrypoint ====


def _parse_args(argv):
    """Parsea `<doc.hk3d>`, `--smoke`, `--close-ms=N`, `--no-autoclose`, `--help`."""
    path = None
    close_ms = None
    for arg in list(argv):
        if arg == "--smoke":
            if close_ms is None:
                close_ms = 200
        elif arg.startswith("--close-ms="):
            close_ms = int(arg.split("=", 1)[1])
        elif arg == "--no-autoclose":
            close_ms = -1
        elif arg in ("-h", "--help"):
            return None, None, True
        elif arg.startswith("-"):
            raise ValueError("opción desconocida: %r" % (arg,))
        else:
            path = arg
    return path, close_ms, False


def main(argv=None):
    """Entrypoint `python -m hk3d.ui.app <doc.hk3d>` (ver docstring del módulo)."""
    args = sys.argv[1:] if argv is None else list(argv)
    path, close_ms, wants_help = _parse_args(args)
    if wants_help:
        print("uso: python -m hk3d.ui.app <doc.hk3d> [--smoke|--close-ms=N]")
        return 0
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(
        [sys.argv[0] if sys.argv else "hk3d"]
    )
    kernel = OccBackend()
    if path is None and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        from .start import StartDialog

        elegido = StartDialog.ask()
        if elegido is None:
            return 0
        if elegido == "example":
            raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            candidato = os.path.join(raiz, "ejemplos", "viga_m3.hk3d")
            if os.path.exists(candidato):
                path = candidato
    document = load(path) if path else Document(name="documento vacío")
    window = MainWindow(document, kernel)
    window.show()
    if close_ms is None:
        env_close = os.environ.get("HK3D_UI_CLOSE_MS")
        if env_close:
            close_ms = int(env_close)
        elif os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            close_ms = 200
    if close_ms is not None and close_ms >= 0:
        QtCore.QTimer.singleShot(int(close_ms), app.quit)
    code = app.exec()
    window.close()
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
