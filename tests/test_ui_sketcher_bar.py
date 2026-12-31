# -*- coding: utf-8 -*-
"""Tests de M13 (S1 y S2): barra de iconos agrupada y redondeo en el croquis."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6 import QtWidgets  # noqa: E402

import hk3d.features  # noqa: E402,F401
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.sketch.entities import Arc  # noqa: E402
from hk3d.ui.sketcher import SketchPanel, TOOL_GROUPS, TOOL_LABELS, TOOLS  # noqa: E402

SKETCH_VACIO = {"points": [], "entities": [], "constraints": []}


class BarraHerramientasTest(unittest.TestCase):
    """S1: barra de iconos agrupada (Crear / Modificar / Restricciones)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _panel(self):
        doc = Document(name="barra")
        feature = doc.add_feature(Feature(type="sketch", name="croquis", params=dict(SKETCH_VACIO)))
        panel = SketchPanel(doc, feature.id)
        panel.resize(900, 600)
        return panel

    def test_grupos_particionan_las_herramientas(self):
        self.assertEqual(list(TOOL_GROUPS.keys()), ["crear", "modificar", "restricciones"])
        del_grupo = set(TOOL_GROUPS["crear"]) | set(TOOL_GROUPS["modificar"]) | set(TOOL_GROUPS["restricciones"])
        self.assertEqual(del_grupo, set(TOOLS))
        self.assertEqual(len(del_grupo), sum(len(g) for g in TOOL_GROUPS.values()))
        self.assertIn("fillet", TOOLS)
        self.assertEqual(TOOL_LABELS["fillet"], "Redondeo")

    def test_cada_herramienta_tiene_boton_con_icono_y_tooltip(self):
        panel = self._panel()
        self.assertEqual(set(panel.tool_buttons), set(TOOLS))
        for nombre, boton in panel.tool_buttons.items():
            self.assertFalse(boton.icon().isNull(), nombre)
            self.assertEqual(boton.toolTip(), TOOL_LABELS[nombre])
            self.assertTrue(boton.isCheckable(), nombre)
        self.assertEqual(panel.tool_groups["modificar"], list(TOOL_GROUPS["modificar"]))

    def test_click_en_boton_activa_la_herramienta_y_sincroniza_el_combo(self):
        panel = self._panel()
        panel.tool_buttons["line"].click()
        self.assertEqual(panel.tool, "line")
        self.assertEqual(panel.tool_combo.currentData(), "line")
        self.assertTrue(panel.tool_buttons["line"].isChecked())
        for nombre, boton in panel.tool_buttons.items():
            if nombre != "line":
                self.assertFalse(boton.isChecked(), nombre)

    def test_set_tool_marca_el_boton(self):
        panel = self._panel()
        panel.set_tool("circle")
        self.assertTrue(panel.tool_buttons["circle"].isChecked())
        self.assertFalse(panel.tool_buttons["line"].isChecked())
        self.assertEqual(panel.tool, "circle")


class FilletEnPanelTest(unittest.TestCase):
    """S2: herramienta Redondeo y `add_fillet` en el panel de croquis."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _panel_con_esquina(self):
        doc = Document(name="fillet")
        feature = doc.add_feature(Feature(type="sketch", name="croquis", params=dict(SKETCH_VACIO)))
        panel = SketchPanel(doc, feature.id)
        v = panel.add_point(0.0, 0.0, fixed=True)
        a = panel.add_point(20.0, 0.0)
        b = panel.add_point(0.0, 20.0)
        linea_a = panel.add_line(v, a)
        linea_b = panel.add_line(v, b)
        return panel, linea_a, linea_b

    def test_radio_por_defecto(self):
        panel, _, _ = self._panel_con_esquina()
        self.assertAlmostEqual(panel.fillet_radius.value(), 5.0, places=6)

    def test_add_fillet_agrega_arco_y_recorta_las_lineas(self):
        panel, linea_a, linea_b = self._panel_con_esquina()
        arco_id = panel.add_fillet(linea_a, linea_b)
        self.assertIsNotNone(arco_id)
        arcos = [e for e in panel.sketch.entities if isinstance(e, Arc)]
        self.assertEqual(len(arcos), 1)
        self.assertEqual(str(arcos[0].id), str(arco_id))
        puntos = panel.sketch_params()["points"]
        mapa = {p["id"]: (p["x"], p["y"]) for p in puntos}
        centro = mapa[str(arcos[0].center)]
        self.assertAlmostEqual(centro[0], 5.0, places=6)
        self.assertAlmostEqual(centro[1], 5.0, places=6)
        inicio = mapa[str(arcos[0].start)]
        fin = mapa[str(arcos[0].end)]
        # El arco se orienta CCW de start a end con el barrido corto (90°).
        self.assertEqual(
            {tuple(round(c, 6) for c in inicio), tuple(round(c, 6) for c in fin)},
            {(0.0, 5.0), (5.0, 0.0)},
        )
        import math

        a0 = math.atan2(inicio[1] - centro[1], inicio[0] - centro[0])
        a1 = math.atan2(fin[1] - centro[1], fin[0] - centro[0])
        barrido = math.degrees((a1 - a0) % (2.0 * math.pi))
        self.assertAlmostEqual(barrido, 90.0, places=6)
        self.assertEqual(panel.solve().converged, True)

    def test_add_fillet_con_radio_invalido_falla(self):
        panel, linea_a, linea_b = self._panel_con_esquina()
        from hk3d.core.errors import Hk3dError

        with self.assertRaises(Hk3dError):
            panel.add_fillet(linea_a, linea_b, radius=50.0)

    def test_herramienta_fillet_pide_dos_clics_sobre_las_lineas(self):
        panel, _, _ = self._panel_con_esquina()
        panel.set_tool("fillet")
        panel._on_canvas_click(10.0, 0.0)
        self.assertEqual([e for e in panel.sketch.entities if isinstance(e, Arc)], [])
        panel._on_canvas_click(0.0, 10.0)
        arcos = [e for e in panel.sketch.entities if isinstance(e, Arc)]
        self.assertEqual(len(arcos), 1)


if __name__ == "__main__":
    unittest.main()
