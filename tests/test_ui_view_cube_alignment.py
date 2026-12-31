# -*- coding: utf-8 -*-
"""Tests: cubo de vistas rotulado como Fusion, animación de alineación y clic en plano."""

import math
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6 import QtWidgets  # noqa: E402

import hk3d.features  # noqa: E402,F401
from hk3d.core.model import Document  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.ui.app import MainWindow  # noqa: E402
from hk3d.ui.viewport import Viewport, ViewportWidget  # noqa: E402


def _viewport():
    vp = Viewport(Document(name="cubo"), width=800, height=600)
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


class CuboRotuladoTest(unittest.TestCase):
    """S1: caras del cubo con rótulo y ejes X/Y/Z de colores."""

    def test_rotulos_en_espanol_por_cara(self):
        caras = {c["name"]: c["label"] for c in _viewport().view_cube_faces()}
        self.assertEqual(caras["superior"], "SUPERIOR")
        self.assertEqual(caras["derecha"], "DERECHA")
        self.assertEqual(caras["posterior"], "POSTERIOR")
        # las seis caras tienen rótulo en español
        self.assertEqual(
            Viewport.CUBE_LABELS,
            {
                "superior": "SUPERIOR",
                "inferior": "INFERIOR",
                "frontal": "FRONTAL",
                "posterior": "POSTERIOR",
                "derecha": "DERECHA",
                "izquierda": "IZQUIERDA",
            },
        )
        for cara in _viewport().view_cube_faces():
            self.assertEqual(cara["label"], Viewport.CUBE_LABELS[cara["name"]])

    def test_ejes_de_colores(self):
        ejes = _viewport().axis_triad()
        self.assertEqual([e["axis"] for e in ejes], ["X", "Y", "Z"])
        self.assertEqual([e["color"] for e in ejes], ["#d64545", "#2f9e44", "#1c7ed6"])
        for eje in ejes:
            self.assertNotEqual(tuple(eje["from"]), tuple(eje["to"]))
            self.assertNotEqual(tuple(eje["from"]), tuple(eje["label"]))


class AlineacionCamaraTest(unittest.TestCase):
    """S2: blancos de cámara (vista o plano) e interpolación suave."""

    def test_target_de_vista_y_aplicar(self):
        vp = _viewport()
        for nombre, normal in (
            ("superior", (0.0, 0.0, 1.0)),
            ("frontal", (0.0, -1.0, 0.0)),
            ("derecha", (1.0, 0.0, 0.0)),
        ):
            vp.apply_camera(vp.camera_target_view(nombre))
            for eje in range(3):
                self.assertAlmostEqual(_direccion(vp)[eje], normal[eje], places=6, msg=nombre)

    def test_target_de_plano(self):
        vp = _viewport()
        plano = {"origin": [0.0, 0.0, 0.0], "normal": [0.0, 1.0, 0.0], "x_axis": [1.0, 0.0, 0.0]}
        vp.apply_camera(vp.camera_target_plane(plano))
        direccion = _direccion(vp)
        self.assertAlmostEqual(direccion[1], 1.0, places=6)
        self.assertAlmostEqual(vp._up[0], 0.0, places=6)
        self.assertAlmostEqual(vp._up[1], 0.0, places=6)
        self.assertAlmostEqual(vp._up[2], -1.0, places=6)

    def test_blend_extremos_y_mitad(self):
        vp = _viewport()
        inicial = vp.camera_state()
        final = vp.camera_target_view("superior")
        self.assertAlmostEqual(vp.blend_camera(inicial, final, 0.0)["position"][0], inicial["position"][0])
        self.assertAlmostEqual(vp.blend_camera(inicial, final, 1.0)["position"][2], final["position"][2])
        medio = vp.blend_camera(inicial, final, 0.5)
        foco = vp.camera_state()["focal_point"]
        self.assertAlmostEqual(medio["focal_point"][0], foco[0], places=6)
        vector = [medio["position"][i] - medio["focal_point"][i] for i in range(3)]
        largo = sum(c * c for c in vector) ** 0.5
        self.assertAlmostEqual(largo, sum((medio["position"][i] - medio["focal_point"][i]) ** 2 for i in range(3)) ** 0.5)
        direccion = [c / largo for c in vector]
        # ni la inicial ni la final: está a medio camino en la esfera
        self.assertGreater(direccion[2], _direccion(vp)[2])
        self.assertLess(direccion[2], 1.0 - 1e-6)
        self.assertAlmostEqual(math.sqrt(sum(c * c for c in medio["up"])), 1.0, places=6)


class EsquinasDelCuboTest(unittest.TestCase):
    """S11: clic en una esquina del cubo → vista isométrica; botón casa."""

    def _vp(self):
        return _viewport()

    def test_esquinas_visibles_con_direccion_unitaria(self):
        esquinas = self._vp().view_cube_corners()
        self.assertTrue(esquinas)
        for esquina in esquinas:
            self.assertEqual(len(esquina["polygon"]), 4)
            self.assertEqual(len(esquina["center"]), 2)
            self.assertEqual(len(esquina["view"]), 3)
            largo = sum(c * c for c in esquina["view"]) ** 0.5
            self.assertAlmostEqual(largo, 1.0, places=6)

    def test_esquina_isometrica_se_pickea(self):
        vp = self._vp()
        esquina = [
            e for e in vp.view_cube_corners() if tuple(e["view"]) == (0.5773502691896258,) * 3
        ][0]
        objetivo = vp.pick_view_cube_target(esquina["center"][0], esquina["center"][1])
        self.assertEqual(objetivo["kind"], "corner")
        self.assertEqual(objetivo["name"], "isometrica")

    def test_click_en_esquina_deja_la_camara_en_isometrica(self):
        from PySide6 import QtWidgets

        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        widget = ViewportWidget(Document(name="iso"), OccBackend(), width=800, height=600)
        widget.viewport.set_camera(
            position=(0.0, -300.0, 0.0),
            focal_point=(0.0, 0.0, 0.0),
            up=(0.0, 0.0, 1.0),
            parallel_scale=120.0,
        )
        esquina = [e for e in widget.viewport.view_cube_corners() if e["name"] == "isometrica"][0]
        resultado = widget.click_at(esquina["center"][0], esquina["center"][1])
        self.assertEqual(resultado, "vista:isometrica")
        widget.finish_animation()
        direccion = _direccion(widget.viewport)
        for eje in range(3):
            self.assertAlmostEqual(abs(direccion[eje]), 0.5773502691896258, places=6)

    def test_boton_casa_vuelve_a_la_isometrica(self):
        vp = self._vp()
        rect = vp.home_rect()
        centro = (rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0)
        objetivo = vp.pick_view_cube_target(centro[0], centro[1])
        self.assertEqual(objetivo["kind"], "home")
        self.assertEqual(objetivo["name"], "inicio")
        self.assertAlmostEqual(abs(objetivo["view"][2]), 0.5773502691896258, places=6)


class AnimacionWidgetTest(unittest.TestCase):
    """S3: el widget anima la transición y termina en el blanco."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _widget(self):
        widget = ViewportWidget(Document(name="anim"), OccBackend(), width=800, height=600)
        widget.viewport.set_camera(
            position=(300.0, 300.0, 300.0),
            focal_point=(0.0, 0.0, 0.0),
            up=(0.0, 0.0, 1.0),
            parallel_scale=120.0,
        )
        return widget

    def test_animar_a_vista_superior(self):
        widget = self._widget()
        self.assertTrue(widget.animate_to_view("superior", duration_ms=200))
        self.assertTrue(widget.is_animating())
        widget.finish_animation()
        self.assertFalse(widget.is_animating())
        self.assertAlmostEqual(_direccion(widget.viewport)[2], 1.0, places=6)

    def test_animar_a_plano(self):
        widget = self._widget()
        plano = {"origin": [0.0, 0.0, 0.0], "normal": [0.0, 1.0, 0.0], "x_axis": [1.0, 0.0, 0.0]}
        self.assertTrue(widget.animate_to_plane(plano, duration_ms=200))
        widget.finish_animation()
        self.assertAlmostEqual(_direccion(widget.viewport)[1], 1.0, places=6)

    def test_click_at_en_cara_del_cubo_anima(self):
        widget = self._widget()
        cara = [c for c in widget.viewport.view_cube_faces() if c["name"] == "derecha"][0]
        resultado = widget.click_at(cara["center"][0], cara["center"][1])
        self.assertEqual(resultado, "vista:derecha")
        widget.finish_animation()
        self.assertAlmostEqual(_direccion(widget.viewport)[0], 1.0, places=6)


class AppClickPlanoTest(unittest.TestCase):
    """S4: clic en un cuadrante crea el croquis y alinea la cámara."""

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

    def test_clic_en_cuadrante_alinea_con_animacion(self):
        window = self._window()
        window.start_plane_pick()
        window.viewport_widget.planePicked.emit("XZ")
        self.assertTrue(window.viewport_widget.is_animating())
        window.viewport_widget.finish_animation()
        feature = window.document.features[window.active_sketch_id]
        self.assertEqual(feature.params["plane"]["name"], "XZ")
        self.assertAlmostEqual(_direccion(window.viewport)[1], 1.0, places=6)

    def test_clic_en_cubo_desde_la_ventana_cambia_la_vista(self):
        window = self._window()
        cara = [c for c in window.viewport.view_cube_faces() if c["name"] == "derecha"][0]
        window.viewport_widget.click_at(cara["center"][0], cara["center"][1])
        window.viewport_widget.finish_animation()
        self.assertAlmostEqual(_direccion(window.viewport)[0], 1.0, places=6)
        self.assertIn("derecha", window.statusBar().currentMessage())


if __name__ == "__main__":
    unittest.main()
