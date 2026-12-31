# -*- coding: utf-8 -*-
"""Tests: orbitar/panear/zoom con el mouse y doble clic en plano (alinear sin crear)."""

import math
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

import hk3d.features  # noqa: E402,F401
from hk3d.core.model import Document  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.ui.app import MainWindow  # noqa: E402
from hk3d.ui.viewport import Viewport, ViewportWidget  # noqa: E402


def _viewport():
    vp = Viewport(Document(name="mouse"), width=800, height=600)
    vp.set_camera(
        position=(300.0, 300.0, 300.0),
        focal_point=(0.0, 0.0, 0.0),
        up=(0.0, 0.0, 1.0),
        parallel_scale=120.0,
    )
    return vp


def _direccion(vp):
    vector = [vp._position[i] - vp._focal_point[i] for i in range(3)]
    largo = sum(c * c for c in vector) ** 0.5
    return [c / largo for c in vector]


class OrbitaZoomTest(unittest.TestCase):
    """Órbita, paneo y zoom sobre la cámara ortográfica."""

    def test_orbitar_cambia_la_direccion_y_conserva_la_distancia(self):
        vp = _viewport()
        antes = _direccion(vp)
        distancia = sum((vp._position[i] - vp._focal_point[i]) ** 2 for i in range(3)) ** 0.5
        vp.orbit_by(60.0, 0.0)
        despues = _direccion(vp)
        self.assertNotAlmostEqual(antes[0], despues[0], places=3)
        nueva = sum((vp._position[i] - vp._focal_point[i]) ** 2 for i in range(3)) ** 0.5
        self.assertAlmostEqual(nueva, distancia, places=6)
        self.assertAlmostEqual(sum(c * c for c in vp._up) ** 0.5, 1.0, places=6)

    def test_orbitar_no_invierte_la_camara(self):
        vp = _viewport()
        vp.orbit_by(0.0, 100000.0)
        direccion = _direccion(vp)
        self.assertLess(abs(direccion[2]), 1.0 - 1e-6)
        right, up, forward = vp._basis()
        self.assertAlmostEqual(sum(c * c for c in right) ** 0.5, 1.0, places=6)
        self.assertAlmostEqual(sum(c * c for c in up) ** 0.5, 1.0, places=6)

    def test_zoom_cambia_la_escala_y_no_la_camara(self):
        vp = _viewport()
        posicion = tuple(vp._position)
        escala = vp._parallel_scale
        vp.zoom_by(0.5)
        self.assertAlmostEqual(vp._parallel_scale, escala * 0.5, places=6)
        self.assertEqual(tuple(vp._position), posicion)
        vp.zoom_by(1.0e9)
        self.assertLessEqual(vp._parallel_scale, 1.0e6)
        vp.zoom_by(1.0e-9)
        self.assertGreaterEqual(vp._parallel_scale, 1.0e-3)

    def test_panear_mueve_foco_y_camara_juntos(self):
        vp = _viewport()
        antes = _direccion(vp)
        foco = tuple(vp._focal_point)
        vp.pan_by(40.0, 0.0)
        self.assertNotEqual(tuple(vp._focal_point), foco)
        despues = _direccion(vp)
        for eje in range(3):
            self.assertAlmostEqual(antes[eje], despues[eje], places=6)


class WidgetMouseTest(unittest.TestCase):
    """Arrastrar orbita, rueda hace zoom, clic sin arrastre sigue pickeando."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _widget(self):
        widget = ViewportWidget(Document(name="w"), OccBackend(), width=800, height=600)
        widget.viewport.set_camera(
            position=(300.0, 300.0, 300.0),
            focal_point=(0.0, 0.0, 0.0),
            up=(0.0, 0.0, 1.0),
            parallel_scale=120.0,
        )
        return widget

    def test_arrastrar_orbita(self):
        widget = self._widget()
        antes = _direccion(widget.viewport)
        widget.drag_start(200.0, 200.0)
        widget.drag_move(280.0, 200.0)
        widget.drag_end()
        despues = _direccion(widget.viewport)
        self.assertNotAlmostEqual(antes[0], despues[0], places=3)

    def test_rueda_hace_zoom(self):
        widget = self._widget()
        escala = widget.viewport._parallel_scale
        widget.wheel_at(400.0, 300.0, 120)
        self.assertLess(widget.viewport._parallel_scale, escala)
        widget.wheel_at(400.0, 300.0, -120)
        self.assertAlmostEqual(widget.viewport._parallel_scale, escala, places=6)

    def test_shift_arrastrar_panea(self):
        widget = self._widget()
        antes = _direccion(widget.viewport)
        foco = tuple(widget.viewport._focal_point)
        widget.drag_start(200.0, 200.0, pan=True)
        widget.drag_move(260.0, 200.0)
        widget.drag_end()
        self.assertNotEqual(tuple(widget.viewport._focal_point), foco)
        for eje in range(3):
            self.assertAlmostEqual(_direccion(widget.viewport)[eje], antes[eje], places=6)

    def test_clic_sin_arrastre_no_orbita(self):
        widget = self._widget()
        antes = _direccion(widget.viewport)
        widget.drag_start(200.0, 200.0)
        widget.drag_move(201.0, 200.0)
        widget.drag_end()
        self.assertEqual(_direccion(widget.viewport), antes)


class AnimacionInterrumpidaTest(unittest.TestCase):
    """Correcciones del review: espera de doble clic, antipodal y cancelación."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _widget(self):
        widget = ViewportWidget(Document(name="w"), OccBackend(), width=800, height=600)
        widget.viewport.set_camera(
            position=(300.0, 300.0, 300.0),
            focal_point=(0.0, 0.0, 0.0),
            up=(0.0, 0.0, 1.0),
            parallel_scale=120.0,
        )
        return widget

    def test_espera_por_defecto_cubre_el_doble_clic_del_sistema(self):
        widget = self._widget()
        self.assertIsNone(widget.plane_click_delay_ms)
        widget.viewport.set_plane_markers(True)
        etiqueta = [m for m in widget.viewport.plane_markers() if m["name"] == "XY"][0]["label"]
        widget.click_at(etiqueta[0], etiqueta[1])
        self.assertTrue(widget.has_pending_plane_click())
        self.assertGreaterEqual(
            widget._plane_timer.interval(), QtWidgets.QApplication.doubleClickInterval()
        )

    def test_blend_antipodal_no_se_queda_clavado(self):
        vp = _viewport()
        inicial = vp.camera_state()
        opuesto = dict(inicial)
        opuesto["position"] = tuple(-c for c in inicial["position"])
        medio = vp.blend_camera(inicial, opuesto, 0.5)
        vector = [medio["position"][i] - medio["focal_point"][i] for i in range(3)]
        largo = sum(c * c for c in vector) ** 0.5
        direccion = [c / largo for c in vector]
        base = _direccion(vp)
        producto = sum(direccion[i] * base[i] for i in range(3))
        self.assertLess(abs(producto), 0.2)

    def test_arrastrar_cancela_la_animacion_en_curso(self):
        widget = self._widget()
        widget.animate_to_view("superior", duration_ms=5000)
        self.assertTrue(widget.is_animating())
        widget.drag_start(200.0, 200.0)
        widget.drag_move(260.0, 200.0)
        widget.drag_end()
        self.assertFalse(widget.is_animating())
        tras_arrastre = _direccion(widget.viewport)
        widget.finish_animation()  # no debe haber nada pendiente que pise la cámara
        self.assertEqual(_direccion(widget.viewport), tras_arrastre)


class DobleClicPlanoTest(unittest.TestCase):
    """Doble clic en un cuadrante: alinea la vista y NO crea croquis."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _window(self):
        window = MainWindow(Document(name="vacio"), OccBackend())
        window.resize(1200, 700)
        window.show()
        self.app.processEvents()
        self.addCleanup(window.close)
        return window

    def test_doble_clic_alinea_sin_crear_croquis(self):
        window = self._window()
        window.start_plane_pick()
        antes = len(window.document.features)
        esquinas = window.viewport.plane_markers()
        etiqueta = [m for m in esquinas if m["name"] == "XZ"][0]["label"]
        resultado = window.viewport_widget.double_click_at(etiqueta[0], etiqueta[1])
        self.assertEqual(resultado, "alinear:XZ")
        self.assertEqual(len(window.document.features), antes)
        self.assertTrue(window.plane_pick_mode)
        window.viewport_widget.finish_animation()
        direccion = _direccion(window.viewport)
        self.assertAlmostEqual(direccion[1], 1.0, places=6)

    def test_clic_simple_diferido_crea_el_croquis(self):
        window = self._window()
        window.start_plane_pick()
        esquinas = window.viewport.plane_markers()
        etiqueta = [m for m in esquinas if m["name"] == "XY"][0]["label"]
        window.viewport_widget.plane_click_delay_ms = 0
        resultado = window.viewport_widget.click_at(etiqueta[0], etiqueta[1])
        self.assertEqual(resultado, "plano:XY")
        self.assertEqual(
            window.document.features[window.active_sketch_id].params["plane"]["name"], "XY"
        )

    def test_clic_simple_con_espera_no_emite_hasta_flush(self):
        window = self._window()
        window.start_plane_pick()
        widget = window.viewport_widget
        widget.plane_click_delay_ms = 5000
        esquinas = window.viewport.plane_markers()
        etiqueta = [m for m in esquinas if m["name"] == "YZ"][0]["label"]
        antes = len(window.document.features)
        widget.click_at(etiqueta[0], etiqueta[1])
        self.assertTrue(widget.has_pending_plane_click())
        self.assertEqual(len(window.document.features), antes)
        widget.flush_plane_click()
        self.assertEqual(
            window.document.features[window.active_sketch_id].params["plane"]["name"], "YZ"
        )


if __name__ == "__main__":
    unittest.main()
