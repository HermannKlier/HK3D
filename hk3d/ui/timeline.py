# -*- coding: utf-8 -*-
"""Timeline de features con scrub (M4: S3).

`Timeline` (QWidget) lista las features del documento en el orden de
`hk3d/core/graph.py::topo_order` y expone una barra de posición (`slider`,
`set_position(k)`) que muestra el estado del documento **hasta la feature `k`**
(features `order[:k]`) sin destruir ni mutar las features posteriores:

- `view_document()` devuelve el documento de vista: para `k == count` es el
  documento abierto (identidad original); para `k < count` es una copia con las
  primeras `k` features en orden topológico (mismos ids y parámetros);
- `geometry_hash()` es el `geometry_hash` del documento de vista (coincide con
  el de un documento truncado a esas `k` features);
- `document` (el documento abierto) nunca se modifica: `doc.to_dict()` es
  idéntico antes y después de mover la barra;
- si alguna feature de la vista tiene una `BrokenReference` (referencia rota o
  excepción del recompute), `error_text()` y `error_label` muestran el error,
  la fila de la feature queda marcada con `BrokenReference` y la feature sigue
  en el documento y en la lista.

API pública (para `hk3d/ui/app.py` y `tests/test_ui_timeline.py`):

- señales: `positionChanged(int)`, `featureSelected(object)`,
  `viewChanged(object)` (emite el `Document` de vista), `errorReported(str)`;
- slots/consultas: `set_document(doc, kernel=None)`, `refresh()`,
  `set_position(k)`, `select_feature(fid)`, `features()`, `items()`,
  `count()`, `view_document()`, `geometry_hash()`, `error_text()`,
  `item_for(fid)`, `has_error`; atributos `position`, `selected_feature_id`,
  `slider`, `list_widget`, `error_label`, `position_label`.

Depende de: `hk3d/core/{graph,model,errors}.py`, `hk3d/features/*` (registro de
implementaciones), `hk3d/kernel/occ.py` y PySide6.
"""

import hk3d.features  # noqa: F401  (registra croquis y las 9 features del grafo)
from PySide6 import QtCore, QtWidgets

from ..core.errors import BrokenReference, Hk3dError
from ..core.graph import recompute, topo_order
from ..core.model import Document, Feature, geometry_hash
from ..kernel.occ import OccBackend

__all__ = ["Timeline"]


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


def _ref_key(feature_id, topo_id, kind):
    return (str(feature_id), str(topo_id), str(kind))


class Timeline(QtWidgets.QWidget):
    """Timeline de features con scrub por estado (ver docstring del módulo)."""

    #: Emitida con la nueva posición (cantidad de features visibles) al mover la barra.
    positionChanged = QtCore.Signal(int)
    #: Emitida con el `feature_id` seleccionado en la lista.
    featureSelected = QtCore.Signal(object)
    #: Emitida con el `Document` de vista (truncado o el original en la posición final).
    viewChanged = QtCore.Signal(object)
    #: Emitida con el mensaje de error de la vista (p. ej. `BrokenReference`).
    errorReported = QtCore.Signal(str)

    def __init__(self, document=None, kernel=None, parent=None):
        super().__init__(parent)
        if document is None:
            document = Document(name="documento vacío")
        self.document = document
        self.kernel = kernel if kernel is not None else OccBackend()
        self.position = 0
        self.selected_feature_id = None
        self._order = []
        self._items = {}
        self._view = document
        self._hash = ""
        self._error_text = ""
        self._error_features = set()
        self._initialized = False
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------- UI ----

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        title = QtWidgets.QLabel("Línea de tiempo", self)
        layout.addWidget(title)

        self.list_widget = QtWidgets.QListWidget(self)
        self.list_widget.setMaximumHeight(120)
        self.list_widget.currentItemChanged.connect(self._on_item_changed)
        layout.addWidget(self.list_widget)

        slider_row = QtWidgets.QHBoxLayout()
        slider_row.addWidget(QtWidgets.QLabel("Posición:", self))
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal, self)
        self.slider.setMinimum(0)
        self.slider.setMaximum(0)
        self.slider.valueChanged.connect(self._on_slider_changed)
        slider_row.addWidget(self.slider, 1)
        self.position_label = QtWidgets.QLabel("0 / 0", self)
        slider_row.addWidget(self.position_label)
        layout.addLayout(slider_row)

        self.error_label = QtWidgets.QLabel("", self)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #b00020;")
        layout.addWidget(self.error_label)

    # --------------------------------------------------------- consultas ---

    def features(self):
        """`feature_id` en orden de `topo_order(doc)`."""
        return list(self._order)

    def items(self):
        """Alias de `features()` (ids en orden topológico)."""
        return list(self._order)

    def count(self):
        """Cantidad de features en la timeline."""
        return len(self._order)

    def view_document(self):
        """Documento de vista del estado actual (`document` en la posición final)."""
        return self._view

    def geometry_hash(self):
        """`geometry_hash` del documento de vista (cadena vacía si no se pudo)."""
        return self._hash

    def error_text(self):
        """Mensaje de error visible en la timeline (cadena vacía si no hay)."""
        return self._error_text

    @property
    def has_error(self):
        """`True` si la vista actual tiene una referencia rota o un error de recompute."""
        return bool(self._error_text)

    def item_for(self, feature_id):
        """`QListWidgetItem` de la feature `feature_id`, o `None`."""
        return self._items.get(str(feature_id))

    # ------------------------------------------------------------- estado ---

    def set_document(self, document, kernel=None):
        """Cambia el documento (y opcionalmente el kernel); arranca en la posición final."""
        self.document = document
        if kernel is not None:
            self.kernel = kernel
        self.selected_feature_id = None
        self._initialized = False
        self.refresh()
        self.set_position(len(self._order))
        return document

    @QtCore.Slot()
    def refresh(self):
        """Reconstruye la lista en orden `topo_order` y recalcula la vista actual."""
        order = topo_order(self.document)
        self._order = list(order)
        if not self._initialized:
            self.position = len(order)
            self._initialized = True
        else:
            self.position = max(0, min(int(self.position), len(order)))
        self._rebuild_list()
        self._apply_position(self.position, emit=False, recompute_view=True)
        return None

    def _rebuild_list(self):
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        self._items = {}
        for index, fid in enumerate(self._order):
            feature = self.document.features.get(fid)
            name = getattr(feature, "name", fid)
            ftype = getattr(feature, "type", "")
            item = QtWidgets.QListWidgetItem("%d. %s (%s)" % (index + 1, name, ftype))
            item.setData(QtCore.Qt.UserRole, fid)
            self._items[fid] = item
            self.list_widget.addItem(item)
        if self.selected_feature_id in self._items:
            self.list_widget.setCurrentItem(self._items[self.selected_feature_id])
        self.list_widget.blockSignals(False)
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(self._order))
        self.slider.setValue(int(self.position))
        self.slider.blockSignals(False)

    def _view_for_position(self, k):
        count = len(self._order)
        if k >= count:
            return self.document
        return _clone_features(self.document, self._order, k)

    def _features_with_broken_refs(self, view, entries):
        owners = set()
        for entry in entries:
            source_id = entry.get("feature_id")
            topo_id = entry.get("topo_id")
            for fid, feature in view.features.items():
                for ref in list(getattr(feature, "inputs", None) or []):
                    if (
                        getattr(ref, "feature_id", None) == source_id
                        and getattr(ref, "topo_id", None) == topo_id
                    ):
                        owners.add(fid)
        return owners

    def _features_with_exception(self, view, exc):
        owners = set()
        feature_id = getattr(exc, "feature_id", None)
        topo_id = getattr(exc, "topo_id", None)
        for fid, feature in view.features.items():
            for ref in list(getattr(feature, "inputs", None) or []):
                if feature_id is None and topo_id is None:
                    continue
                if (
                    getattr(ref, "feature_id", None) == feature_id
                    and getattr(ref, "topo_id", None) == topo_id
                ):
                    owners.add(fid)
        return owners

    def _apply_position(self, k, emit=True, recompute_view=True):
        k = max(0, min(int(k), len(self._order)))
        self.position = k
        if self.slider.value() != k:
            self.slider.blockSignals(True)
            self.slider.setValue(k)
            self.slider.blockSignals(False)
        self.position_label.setText("%d / %d" % (k, len(self._order)))

        if recompute_view:
            error = ""
            error_features = set()
            digest = ""
            view = self._view_for_position(k)
            fatal = None
            report = None
            try:
                report = recompute(view, self.kernel, raise_broken=False)
            except Hk3dError as exc:
                fatal = exc
            if fatal is not None:
                error = "BrokenReference: %s" % fatal if isinstance(
                    fatal, BrokenReference
                ) else str(fatal)
                error_features = self._features_with_exception(view, fatal)
            else:
                broken = list(getattr(report, "broken_refs", None) or [])
                if broken:
                    parts = []
                    for entry in broken:
                        parts.append(
                            "BrokenReference(feature_id=%s, topo_id=%s, kind=%s, reason=%s)"
                            % (
                                entry.get("feature_id"),
                                entry.get("topo_id"),
                                entry.get("kind"),
                                entry.get("reason"),
                            )
                        )
                    error = "; ".join(parts)
                    error_features = self._features_with_broken_refs(view, broken)
                try:
                    digest = geometry_hash(view, self.kernel)
                except Hk3dError as exc:
                    message = "BrokenReference: %s" % exc if isinstance(
                        exc, BrokenReference
                    ) else str(exc)
                    error = message if not error else "%s; %s" % (error, message)
                    error_features |= self._features_with_exception(view, exc)

            self._view = view
            self._hash = digest
            self._error_text = error
            self._error_features = set(error_features)
            self.error_label.setText(error)
            self._refresh_item_markers()

        if emit:
            self.positionChanged.emit(k)
            self.viewChanged.emit(self._view)
            if self._error_text:
                self.errorReported.emit(self._error_text)
        return k

    def _refresh_item_markers(self):
        for index, fid in enumerate(self._order):
            item = self._items.get(fid)
            if item is None:
                continue
            feature = self.document.features.get(fid)
            name = getattr(feature, "name", fid)
            ftype = getattr(feature, "type", "")
            text = "%d. %s (%s)" % (index + 1, name, ftype)
            tooltip = ""
            if fid in self._error_features:
                text += " · BrokenReference"
                tooltip = self._error_text
            item.setText(text)
            item.setToolTip(tooltip)

    # ------------------------------------------------------------- slots ---

    @QtCore.Slot(int)
    def set_position(self, k):
        """Muestra el documento hasta la feature `k` (0..count) sin destruir el resto."""
        return self._apply_position(k, emit=True, recompute_view=True)

    @QtCore.Slot(int)
    def _on_slider_changed(self, value):
        self._apply_position(int(value), emit=True, recompute_view=True)

    def select_feature(self, feature_id):
        """Selecciona la feature en la lista y emite `featureSelected`."""
        feature_id = None if feature_id is None else str(feature_id)
        item = self._items.get(feature_id)
        if item is None:
            return None
        self.selected_feature_id = feature_id
        self.list_widget.blockSignals(True)
        self.list_widget.setCurrentItem(item)
        self.list_widget.blockSignals(False)
        self.featureSelected.emit(feature_id)
        return feature_id

    def _on_item_changed(self, current, _previous):
        if current is None:
            return
        fid = current.data(QtCore.Qt.UserRole)
        if fid is None:
            return
        fid = str(fid)
        if fid == self.selected_feature_id:
            return
        self.selected_feature_id = fid
        self.featureSelected.emit(fid)
