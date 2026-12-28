# -*- coding: utf-8 -*-
"""Inspector de propiedades de HK3D (M4: S5).

Panel Qt (`Inspector`, un `QWidget`) que edita los parámetros del documento
(`Document.parameters`) y los de la feature seleccionada usando el evaluador
seguro de expresiones de `hk3d/core/parameters.py` (`"L/2"`, `"254"`,
`"sqrt(2)*B"`, …). Cada aplicación válida:

1. valida la expresión **antes** de tocar nada (`ExpressionError`/
   `ParameterCycle` -> no se muta el documento: cero estado parcial);
2. escribe el valor y llama a `hk3d/core/graph.py::recompute` con el kernel del
   panel;
3. si el recompute falla (`BrokenReference`, `ExpressionError`, `KernelError`,
   cualquier `Hk3dError`) revierte el parámetro y devuelve el mensaje.

Qué se guarda en el documento:

- **parámetros del documento** (`Document.parameters`): el valor **resuelto**
  (`float`). Escribir `"L/2"` en `H` con `L = 254.0` deja `H = 127.0` en
  `doc.parameters` (criterio S5). La expresión es sintaxis de entrada, el valor
  es lo que el documento guarda.
- **parámetros de la feature** (`Feature.params`): la **expresión** tal como se
  escribió si el valor es texto (el núcleo la evalúa en cada recompute, igual
  que `params={"depth": "L"}`), o el número si se pasa un número. Así el
  vínculo paramétrico con el documento no se pierde (S5/S8).

Contrato de resultado: todas las aplicaciones devuelven un `dict` con

    {
      "ok": bool,                   # True si se aplicó y recomputó
      "scope": "document" | "feature",
      "name": str,                  # nombre del parámetro editado
      "expression": str,            # texto escrito por el usuario
      "feature_id": str | None,     # feature editada (None en scope documento)
      "value": float | None,        # valor resuelto (None si hubo error)
      "stored": object | None,      # valor realmente escrito en el documento
      "error": str | None,          # mensaje de la excepción, o None
      "error_type": str | None,     # "ExpressionError" | "ParameterCycle" |
                                    # "BrokenReference" | "KernelError" |
                                    # "UnknownFeature" | …
      "topo_id": str | None,        # topo_id afectado si BrokenReference
      "report": RecomputeReport | None,
      "exception": Hk3dError | None,
    }

API pública (para `hk3d/ui/app.py`, `hk3d/ui/timeline.py` y
`tests/test_ui_viga.py`):

- `apply_parameter(doc, kernel, name, expression, feature_id=None) -> dict`:
  lógica pura (sin Qt) que usan los slots del panel.
- `Inspector(document=None, kernel=None, parent=None)`: el panel.
  - señales: `documentChanged(object)` (emite el `Document`),
    `documentRecomputed(object)` (emite el `RecomputeReport`),
    `errorReported(str)` (emite el mensaje de error),
    `featureSelected(object)` (emite el `feature_id` o `None`).
  - slots invocables en offscreen (todos devuelven el `dict` de resultado):
    - `apply_document_parameter(name, expression)`
    - `apply_feature_parameter(feature_id, name, expression)`
    - `apply_parameter(name, expression)` (rutea según la selección)
    - `select_feature(feature_id)` (None vuelve al alcance documento)
    - `set_document(document, kernel=None)`
    - `refresh()`
  - consultas: `selected_feature()`, `document_parameters()`,
    `feature_parameters(feature_id=None)`, `error_text()`, y los atributos
    `last_result`, `last_report`, `last_error`, `broken_reference`.
  - widgets editables (usados por los tests y por el mouse):
    `name_field`, `expression_field`, `apply_document_button`,
    `apply_feature_button`, `document_table`, `feature_table`, `error_label`.

Depende de: `hk3d/core/{parameters,graph,errors,model}.py`,
`hk3d/features/*` (registra las implementaciones en el registro global del
grafo), `hk3d/kernel/occ.py` y PySide6. No importa `hk3d/ui/app.py`.
"""

import hk3d.features  # noqa: F401  (registra croquis y las 9 features del grafo)
from ..core.errors import ExpressionError, Hk3dError
from ..core.graph import recompute
from ..core.model import Document
from ..core.parameters import evaluate
from ..kernel.occ import OccBackend

__all__ = ["Inspector", "InspectorPanel", "apply_parameter"]

#: Centinela para distinguir «parámetro ausente» de un valor guardado.
_MISSING = object()


# ----------------------------------------------------------- lógica pura ---


def _result(
    ok,
    scope,
    name,
    expression,
    feature_id=None,
    value=None,
    stored=None,
    error=None,
    error_type=None,
    topo_id=None,
    report=None,
    exception=None,
):
    """Arma el `dict` de resultado documentado en el docstring del módulo."""
    return {
        "ok": bool(ok),
        "scope": scope,
        "name": name,
        "expression": expression,
        "feature_id": feature_id,
        "value": value,
        "stored": stored,
        "error": error,
        "error_type": error_type,
        "topo_id": topo_id,
        "report": report,
        "exception": exception,
    }


def _text(expression):
    """Texto del campo de expresión (los números se aceptan tal cual)."""
    if isinstance(expression, str):
        return expression.strip()
    return str(expression)


def _resolved_document_value(doc, name, expression):
    """Valor resuelto de `name = expression` contra `doc.parameters` (sin mutar).

    Se evalúa con un diccionario candidato que ya incluye el valor nuevo, así
    una autorreferencia se detecta como `ParameterCycle` y un nombre
    desconocido o una expresión no expresable como `ExpressionError`.
    """
    candidate = dict(doc.parameters)
    candidate[name] = expression.strip() if isinstance(expression, str) else expression
    return evaluate(candidate[name], candidate)


def _resolved_feature_value(doc, name, expression):
    """Valor resuelto de un parámetro de feature contra `doc.parameters`."""
    return evaluate(expression.strip() if isinstance(expression, str) else expression,
                    doc.parameters)


def _stored_feature_value(expression):
    """Lo que se guarda en `Feature.params`: la expresión si es texto, si no el número."""
    if isinstance(expression, str):
        return expression.strip()
    return float(expression)


def apply_parameter(doc, kernel, name, expression, feature_id=None):
    """Aplica `expression` al parámetro `name` y recomputa (ver contrato arriba).

    Con `feature_id=None` edita `doc.parameters[name]` y guarda el valor
    resuelto; con `feature_id` edita `doc.features[feature_id].params[name]` y
    guarda la expresión. Ante cualquier error (`ExpressionError`,
    `ParameterCycle`, `BrokenReference` u otro `Hk3dError`) el documento queda
    exactamente como estaba. Un `feature_id` inexistente devuelve `ok=False`,
    `error_type="UnknownFeature"`.
    """
    scope = "document" if feature_id is None else "feature"
    param_name = str(name or "").strip()
    label = _text(expression)
    if not param_name:
        exc = ExpressionError("nombre de parámetro vacío")
        return _result(
            False, scope, param_name, label, feature_id,
            error=str(exc), error_type=type(exc).__name__, exception=exc,
        )
    if feature_id is None:
        container = doc.parameters
    else:
        feature = doc.features.get(feature_id)
        if feature is None:
            exc = ValueError("no hay feature con id %r en el documento" % (feature_id,))
            return _result(
                False, scope, param_name, label, feature_id,
                error=str(exc), error_type="UnknownFeature", exception=None,
            )
        container = feature.params

    # 1) Validación antes de mutar: nada de estado parcial.
    try:
        if feature_id is None:
            resolved = _resolved_document_value(doc, param_name, expression)
            stored = float(resolved)
        else:
            resolved = _resolved_feature_value(doc, param_name, expression)
            stored = _stored_feature_value(expression)
    except Hk3dError as exc:
        return _result(
            False, scope, param_name, label, feature_id,
            error=str(exc), error_type=type(exc).__name__, exception=exc,
        )

    # 2) Se escribe el valor y se recomputa; si falla, se revierte el parámetro.
    previous = container.get(param_name, _MISSING)
    container[param_name] = stored
    try:
        report = recompute(doc, kernel)
    except Hk3dError as exc:
        if previous is _MISSING:
            container.pop(param_name, None)
        else:
            container[param_name] = previous
        return _result(
            False, scope, param_name, label, feature_id,
            error=str(exc),
            error_type=type(exc).__name__,
            topo_id=getattr(exc, "topo_id", None),
            exception=exc,
        )
    return _result(
        True, scope, param_name, label, feature_id,
        value=float(resolved), stored=stored, report=report,
    )


def _format_value(value):
    """Texto legible de un valor de parámetro para las tablas del panel."""
    if isinstance(value, bool) or value is None:
        return repr(value)
    if isinstance(value, (int, float)):
        return "%.6g" % float(value)
    if isinstance(value, str):
        return value
    text = repr(value)
    return text if len(text) <= 48 else text[:45] + "..."


# ------------------------------------------------------------------ Qt -----


def _build_inspector_class():
    """Define `Inspector` (PySide6 se importa acá; ver `hk3d/ui/__init__.py`)."""
    from PySide6 import QtCore, QtWidgets

    class Inspector(QtWidgets.QWidget):
        """Panel de propiedades: parámetros del documento y de la feature seleccionada.

        Uso desde `hk3d/ui/app.py`:

            self.inspector = Inspector(doc, kernel, parent=self)
            layout.addWidget(self.inspector)
            self.inspector.documentRecomputed.connect(self._on_recomputed)
            self.inspector.errorReported.connect(self._on_inspector_error)
            # al seleccionar una feature en la timeline/árbol:
            self.inspector.select_feature(feature_id)

        Los botones del panel invocan exactamente los mismos slots
        (`apply_document_parameter`, `apply_feature_parameter`,
        `apply_parameter`) que se pueden llamar en modo `offscreen`.
        """

        #: Emitida con el `Document` después de aplicar y recomputar con éxito.
        documentChanged = QtCore.Signal(object)
        #: Emitida con el `RecomputeReport` de un recompute exitoso.
        documentRecomputed = QtCore.Signal(object)
        #: Emitida con el mensaje de error cuando la aplicación falla.
        errorReported = QtCore.Signal(str)
        #: Emitida con el `feature_id` seleccionado (o `None` para el documento).
        featureSelected = QtCore.Signal(object)

        def __init__(self, document=None, kernel=None, parent=None):
            super().__init__(parent)
            if document is None:
                document = Document(name="documento vacío")
            if kernel is None:
                kernel = OccBackend()
            self.document = document
            self.kernel = kernel
            self._selected = None
            self.last_result = None
            self.last_report = None
            self.last_error = None
            self.broken_reference = None
            self._build_ui()
            self.refresh()

        # ------------------------------------------------------- UI ----

        def _build_ui(self):
            layout = QtWidgets.QVBoxLayout(self)

            document_box = QtWidgets.QGroupBox("Parámetros del documento", self)
            document_layout = QtWidgets.QVBoxLayout(document_box)
            self.document_table = QtWidgets.QTableWidget(0, 2, document_box)
            self.document_table.setHorizontalHeaderLabels(["Parámetro", "Valor"])
            self.document_table.horizontalHeader().setStretchLastSection(True)
            self.document_table.cellClicked.connect(
                lambda row, _col: self._pick_name(self.document_table, row)
            )
            document_layout.addWidget(self.document_table)
            layout.addWidget(document_box)

            feature_box = QtWidgets.QGroupBox("Feature seleccionada", self)
            feature_layout = QtWidgets.QVBoxLayout(feature_box)
            self.feature_label = QtWidgets.QLabel("Sin feature seleccionada", feature_box)
            feature_layout.addWidget(self.feature_label)
            self.feature_table = QtWidgets.QTableWidget(0, 2, feature_box)
            self.feature_table.setHorizontalHeaderLabels(["Parámetro", "Valor"])
            self.feature_table.horizontalHeader().setStretchLastSection(True)
            self.feature_table.cellClicked.connect(
                lambda row, _col: self._pick_name(self.feature_table, row)
            )
            feature_layout.addWidget(self.feature_table)
            layout.addWidget(feature_box)

            edit_box = QtWidgets.QGroupBox("Editar parámetro", self)
            edit_layout = QtWidgets.QFormLayout(edit_box)
            self.name_field = QtWidgets.QLineEdit(edit_box)
            self.expression_field = QtWidgets.QLineEdit(edit_box)
            self.name_field.setPlaceholderText("nombre (p. ej. H)")
            self.expression_field.setPlaceholderText("valor o expresión (p. ej. L/2)")
            edit_layout.addRow("Nombre", self.name_field)
            edit_layout.addRow("Valor / expresión", self.expression_field)
            buttons = QtWidgets.QHBoxLayout()
            self.apply_document_button = QtWidgets.QPushButton(
                "Aplicar al documento", edit_box
            )
            self.apply_feature_button = QtWidgets.QPushButton(
                "Aplicar a la feature", edit_box
            )
            self.apply_document_button.clicked.connect(self._on_apply_document_clicked)
            self.apply_feature_button.clicked.connect(self._on_apply_feature_clicked)
            buttons.addWidget(self.apply_document_button)
            buttons.addWidget(self.apply_feature_button)
            edit_layout.addRow(buttons)
            layout.addWidget(edit_box)

            self.error_label = QtWidgets.QLabel("", self)
            self.error_label.setWordWrap(True)
            self.error_label.setStyleSheet("color: #b00020;")
            layout.addWidget(self.error_label)
            layout.addStretch(1)

        # -------------------------------------------------- consultas ----

        def set_document(self, document, kernel=None):
            """Cambia el documento editado y refresca el panel."""
            self.document = document
            if kernel is not None:
                self.kernel = kernel
            self._selected = None
            self.last_result = None
            self.last_report = None
            self.last_error = None
            self.broken_reference = None
            self.error_label.setText("")
            self.refresh()

        def select_feature(self, feature_id):
            """Selecciona la feature editada (`None` vuelve a los del documento)."""
            if feature_id is not None and feature_id not in self.document.features:
                feature_id = None
            self._selected = feature_id
            self.refresh()
            self.featureSelected.emit(feature_id)
            return feature_id

        def selected_feature(self):
            """`feature_id` seleccionado, o `None` si el alcance es el documento."""
            return self._selected

        def document_parameters(self):
            """Copia `{nombre: valor}` de `Document.parameters`."""
            return dict(self.document.parameters)

        def feature_parameters(self, feature_id=None):
            """`{nombre: valor}` de `Feature.params` (por defecto la seleccionada)."""
            fid = self._selected if feature_id is None else feature_id
            feature = self.document.features.get(fid)
            if feature is None:
                return {}
            return dict(feature.params)

        def error_text(self):
            """Mensaje de error visible en el panel (cadena vacía si no hay)."""
            return self.error_label.text()

        # ---------------------------------------------------- slots ----

        @QtCore.Slot(str, str, result=object)
        def apply_document_parameter(self, name, expression):
            """Aplica `expression` a `Document.parameters[name]` y recomputa."""
            return self._handle(
                apply_parameter(self.document, self.kernel, name, expression)
            )

        @QtCore.Slot(str, str, str, result=object)
        def apply_feature_parameter(self, feature_id, name, expression):
            """Aplica `expression` a `Feature.params[name]` de `feature_id` y recomputa."""
            return self._handle(
                apply_parameter(
                    self.document, self.kernel, name, expression, feature_id=feature_id
                )
            )

        @QtCore.Slot(str, str, result=object)
        def apply_parameter(self, name, expression):
            """Aplica el parámetro en el alcance seleccionado (feature o documento)."""
            if self._selected is None:
                return self.apply_document_parameter(name, expression)
            return self.apply_feature_parameter(self._selected, name, expression)

        @QtCore.Slot()
        def refresh(self):
            """Recarga las tablas de parámetros y la etiqueta de la feature."""
            self._fill_table(self.document_table, self.document.parameters)
            feature = self.document.features.get(self._selected)
            if feature is None:
                self._selected = None
                self.feature_label.setText("Sin feature seleccionada")
                self._fill_table(self.feature_table, {})
                self.apply_feature_button.setEnabled(False)
            else:
                self.feature_label.setText(
                    "Feature: %s (%s)" % (feature.name, feature.type)
                )
                self._fill_table(self.feature_table, feature.params)
                self.apply_feature_button.setEnabled(True)
            return None

        # ---------------------------------------------- implementación ----

        def _handle(self, result):
            """Guarda el resultado, actualiza el panel y emite las señales."""
            self.last_result = result
            if result["ok"]:
                self.last_error = None
                self.broken_reference = None
                self.last_report = result["report"]
                self.error_label.setText("")
                self.refresh()
                self.documentChanged.emit(self.document)
                self.documentRecomputed.emit(result["report"])
            else:
                self.last_error = result["error"]
                self.last_report = None
                exception = result.get("exception")
                self.broken_reference = (
                    exception
                    if result["error_type"] == "BrokenReference"
                    else None
                )
                self.error_label.setText(result["error"] or "")
                self.errorReported.emit(result["error"] or "")
            return result

        def _fill_table(self, table, parameters):
            table.setRowCount(len(parameters))
            for row, (name, value) in enumerate(parameters.items()):
                table.setItem(row, 0, QtWidgets.QTableWidgetItem(str(name)))
                table.setItem(row, 1, QtWidgets.QTableWidgetItem(_format_value(value)))

        def _pick_name(self, table, row):
            """Clic en una fila: copia el nombre y el valor a los campos de edición."""
            item = table.item(row, 0)
            if item is not None:
                self.name_field.setText(item.text())
            value_item = table.item(row, 1)
            if value_item is not None:
                self.expression_field.setText(value_item.text())

        def _on_apply_document_clicked(self):
            self.apply_document_parameter(
                self.name_field.text(), self.expression_field.text()
            )

        def _on_apply_feature_clicked(self):
            if self._selected is None:
                message = "seleccioná una feature para editar sus parámetros"
                self.last_error = message
                self.error_label.setText(message)
                self.errorReported.emit(message)
                return
            self.apply_feature_parameter(
                self._selected, self.name_field.text(), self.expression_field.text()
            )

    Inspector.__qualname__ = "Inspector"
    return Inspector


Inspector = _build_inspector_class()

#: Alias del panel (mismo objeto), por comodidad para `app.py`.
InspectorPanel = Inspector
