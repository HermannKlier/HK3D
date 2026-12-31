# -*- coding: utf-8 -*-
"""Tests: borrar entidades del croquis desde la barra y con la tecla Supr."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

import hk3d.features  # noqa: E402,F401
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.ui.sketcher import SketchPanel  # noqa: E402

SKETCH_VACIO = {"points": [], "entities": [], "constraints": []}


class BorrarEnCroquisTest(unittest.TestCase):
    """Borrado visible: botón en la barra y teclado sobre el lienzo."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _panel_con_linea(self):
        doc = Document(name="borrar")
        feature = doc.add_feature(Feature(type="sketch", name="croquis", params=dict(SKETCH_VACIO)))
        panel = SketchPanel(doc, feature.id)
        p1 = panel.add_point(0.0, 0.0, fixed=True)
        p2 = panel.add_point(20.0, 0.0)
        linea = panel.add_line(p1, p2)
        return panel, linea

    def test_boton_borrar_visible_con_icono_y_tooltip(self):
        panel, _ = self._panel_con_linea()
        boton = panel.delete_button
        self.assertFalse(boton.icon().isNull())
        self.assertEqual(boton.toolTip(), "Borrar seleccionado")
        # `tool_groups` sigue siendo la partición exacta de `TOOLS`.
        self.assertEqual(panel.tool_groups["modificar"], ["trim", "offset", "mirror", "fillet"])

    def test_boton_borrar_elimina_la_entidad_seleccionada(self):
        panel, linea = self._panel_con_linea()
        panel.select_entity(linea)
        panel.delete_button.click()
        self.assertEqual(panel.sketch.entities, [])
        self.assertIsNone(panel.selected())

    def test_tecla_supr_elimina_la_entidad_seleccionada(self):
        panel, linea = self._panel_con_linea()
        panel.select_entity(linea)
        evento = QtGui.QKeyEvent(
            QtCore.QEvent.KeyPress, QtCore.Qt.Key_Delete, QtCore.Qt.NoModifier
        )
        panel.canvas.keyPressEvent(evento)
        self.assertEqual(panel.sketch.entities, [])

    def test_tecla_backspace_tambien_borra(self):
        panel, linea = self._panel_con_linea()
        panel.select_entity(linea)
        evento = QtGui.QKeyEvent(
            QtCore.QEvent.KeyPress, QtCore.Qt.Key_Backspace, QtCore.Qt.NoModifier
        )
        panel.canvas.keyPressEvent(evento)
        self.assertEqual(panel.sketch.entities, [])

    def test_borrar_sin_seleccion_no_falla(self):
        panel, _ = self._panel_con_linea()
        self.assertIsNone(panel.delete_selection())
        self.assertEqual(len(panel.sketch.entities), 1)

    def test_otra_tecla_no_borra(self):
        panel, _ = self._panel_con_linea()
        panel.select_entity(panel.sketch.entities[0].id)
        evento = QtGui.QKeyEvent(
            QtCore.QEvent.KeyPress, QtCore.Qt.Key_A, QtCore.Qt.NoModifier
        )
        panel.canvas.keyPressEvent(evento)
        self.assertEqual(len(panel.sketch.entities), 1)


if __name__ == "__main__":
    unittest.main()
