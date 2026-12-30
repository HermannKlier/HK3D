# -*- coding: utf-8 -*-
"""Tests de M12: superficies (loft/sweep/boolean/sew), espesor y NURBS."""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401
from hk3d.core.errors import Hk3dError  # noqa: E402
from hk3d.core.graph import recompute  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.kernel.shapes import shape_kind, unique_subshapes  # noqa: E402


def _croquis(lado, plane=None, nombre="croquis", origen=(0.0, 0.0, 0.0)):
    x0, y0 = origen[0], origen[1]
    puntos = [(x0, y0), (x0 + lado, y0), (x0 + lado, y0 + lado), (x0, y0 + lado)]
    datos = {
        "points": [
            {"id": "p%d" % i, "x": x, "y": y, "fixed": (i == 0)}
            for i, (x, y) in enumerate(puntos)
        ],
        "entities": [
            {"id": "L%d" % i, "type": "line", "p1": "p%d" % i, "p2": "p%d" % ((i + 1) % 4)}
            for i in range(4)
        ],
        "constraints": [],
    }
    if plane is not None:
        datos["plane"] = plane
    return Feature(type="sketch", name=nombre, params=datos)


def _plano_z(z):
    return {
        "name": "XY",
        "origin": [0.0, 0.0, float(z)],
        "normal": [0.0, 0.0, 1.0],
        "x_axis": [1.0, 0.0, 0.0],
    }


class SuperficiesLoftSweepTest(unittest.TestCase):
    """S1: superficies abiertas por loft y sweep."""

    def test_surface_loft_area_y_shell(self):
        doc = Document(name="superficie-loft")
        base = doc.add_feature(_croquis(20.0, nombre="base 20x20"))
        alto = doc.add_feature(_croquis(20.0, plane=_plano_z(20.0), nombre="tope 20x20"))
        sup = doc.add_feature(
            Feature(
                type="surface_loft",
                name="manto",
                params={"ruled": {"value": True}},
                inputs=[Ref(base.id, "profile", "face"), Ref(alto.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[sup.id].shape
        self.assertIsNotNone(forma)
        self.assertEqual(shape_kind(forma), "shell")
        self.assertAlmostEqual(kernel.area(forma), 1600.0, delta=1600.0 * 0.001)
        self.assertTrue(kernel.validate(forma))

    def test_surface_sweep_area_y_shell(self):
        doc = Document(name="superficie-sweep")
        perfil = doc.add_feature(_croquis(10.0, nombre="perfil 10x10"))
        barrido = doc.add_feature(
            Feature(
                type="surface_sweep",
                name="tubo",
                params={"path": [[0.0, 0.0, 0.0], [0.0, 0.0, 30.0]]},
                inputs=[Ref(perfil.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[barrido.id].shape
        self.assertIsNotNone(forma)
        self.assertEqual(shape_kind(forma), "shell")
        self.assertAlmostEqual(kernel.area(forma), 1200.0, delta=1200.0 * 0.001)
        self.assertTrue(kernel.validate(forma))


def _documento_manto_20():
    """Documento con el manto lateral (lámina) de un prisma 20x20x20."""
    doc = Document(name="manto")
    base = doc.add_feature(_croquis(20.0, nombre="base 20x20"))
    alto = doc.add_feature(_croquis(20.0, plane=_plano_z(20.0), nombre="tope 20x20"))
    manto = doc.add_feature(
        Feature(
            type="surface_loft",
            name="manto",
            params={"ruled": {"value": True}},
            inputs=[Ref(base.id, "profile", "face"), Ref(alto.id, "profile", "face")],
        )
    )
    return doc, manto


class EspesorTest(unittest.TestCase):
    """S2: feature `thickness` sobre una lámina o un croquis."""

    def test_espesor_de_croquis_plano(self):
        doc = Document(name="espesor-plano")
        croquis = doc.add_feature(_croquis(20.0, nombre="cara 20x20"))
        espesor = doc.add_feature(
            Feature(
                type="thickness",
                name="espesor",
                params={"thickness": 2.0},
                inputs=[Ref(croquis.id, "profile", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[espesor.id].shape
        self.assertEqual(shape_kind(forma), "solid")
        self.assertAlmostEqual(kernel.volume(forma), 800.0, delta=800.0 * 0.001)
        self.assertTrue(kernel.validate(forma))

    def test_espesor_invalido(self):
        doc = Document(name="espesor-invalido")
        croquis = doc.add_feature(_croquis(20.0, nombre="cara 20x20"))
        doc.add_feature(
            Feature(
                type="thickness",
                name="espesor",
                params={"thickness": 0.0},
                inputs=[Ref(croquis.id, "profile", "face")],
            )
        )
        with self.assertRaises(Hk3dError) as contexto:
            recompute(doc, OccBackend())
        self.assertIn("espesor", str(contexto.exception))

    def test_espesor_manto_hacia_dentro(self):
        doc, manto = _documento_manto_20()
        espesor = doc.add_feature(
            Feature(
                type="thickness",
                name="espesor",
                params={"thickness": 1.0, "direction": {"kind": "in"}},
                inputs=[Ref(manto.id, "body", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[espesor.id].shape
        self.assertEqual(shape_kind(forma), "solid")
        self.assertAlmostEqual(kernel.volume(forma), 1520.0, delta=1520.0 * 0.005)
        self.assertTrue(kernel.validate(forma))

    def test_espesor_manto_hacia_fuera(self):
        doc, manto = _documento_manto_20()
        espesor = doc.add_feature(
            Feature(
                type="thickness",
                name="espesor",
                params={"thickness": 1.0},
                inputs=[Ref(manto.id, "body", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[espesor.id].shape
        self.assertEqual(shape_kind(forma), "solid")
        self.assertAlmostEqual(kernel.volume(forma), 1680.0, delta=1680.0 * 0.005)
        self.assertTrue(kernel.validate(forma))


def _manto(doc, z0, z1, dx=0.0, dy=0.0, lado=20.0, nombre="manto"):
    """Lámina lateral de un prisma entre z0 y z1, desplazado (dx, dy)."""
    base = doc.add_feature(
        _croquis(lado, plane=_plano_z(z0), nombre=nombre + " base", origen=(dx, dy))
    )
    alto = doc.add_feature(
        _croquis(lado, plane=_plano_z(z1), nombre=nombre + " tope", origen=(dx, dy))
    )
    return doc.add_feature(
        Feature(
            type="surface_loft",
            name=nombre,
            params={"ruled": {"value": True}},
            inputs=[Ref(base.id, "profile", "face"), Ref(alto.id, "profile", "face")],
        )
    )


class BooleanSuperficiesTest(unittest.TestCase):
    """S3: boolean de superficies entre láminas."""

    def _recompute_boolean(self, operacion):
        doc = Document(name="boolean-superficie")
        a = _manto(doc, 0.0, 20.0, nombre="A")
        b = _manto(doc, 0.0, 20.0, dx=10.0, nombre="B")
        oper = doc.add_feature(
            Feature(
                type="surface_boolean",
                name="operacion",
                params={"operation": {"kind": operacion}},
                inputs=[Ref(a.id, "body", "face"), Ref(b.id, "body", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        return kernel, reporte[oper.id].shape

    def test_common_entre_mantos(self):
        kernel, forma = self._recompute_boolean("common")
        self.assertAlmostEqual(kernel.area(forma), 400.0, delta=400.0 * 0.001)
        self.assertTrue(kernel.validate(forma))

    def test_cut_entre_mantos(self):
        kernel, forma = self._recompute_boolean("cut")
        self.assertAlmostEqual(kernel.area(forma), 1200.0, delta=1200.0 * 0.001)
        self.assertTrue(kernel.validate(forma))

    def test_operacion_invalida(self):
        doc = Document(name="boolean-invalida")
        a = _manto(doc, 0.0, 20.0, nombre="A")
        b = _manto(doc, 0.0, 20.0, dx=10.0, nombre="B")
        doc.add_feature(
            Feature(
                type="surface_boolean",
                name="operacion",
                params={"operation": {"kind": "sumar"}},
                inputs=[Ref(a.id, "body", "face"), Ref(b.id, "body", "face")],
            )
        )
        with self.assertRaises(Hk3dError) as contexto:
            recompute(doc, OccBackend())
        self.assertIn("opción", str(contexto.exception))


class SewTest(unittest.TestCase):
    """S3: costura de láminas y caras."""

    def test_sew_de_cubo_da_solido(self):
        kernel = OccBackend()
        caras = unique_subshapes(kernel.make_box(10.0, 10.0, 10.0), "face")
        self.assertEqual(len(caras), 6)
        forma = kernel.sew(caras)
        self.assertEqual(shape_kind(forma), "solid")
        self.assertAlmostEqual(kernel.volume(forma), 1000.0, delta=1000.0 * 0.001)
        self.assertTrue(kernel.validate(forma))

    def test_sew_preserva_varios_componentes(self):
        kernel = OccBackend()
        caras_a = unique_subshapes(kernel.make_box(10.0, 10.0, 10.0), "face")
        caja_b = kernel.place(kernel.make_box(10.0, 10.0, 10.0), origin=(50.0, 0.0, 0.0))
        caras_b = unique_subshapes(caja_b, "face")
        forma = kernel.sew(list(caras_a) + list(caras_b))
        self.assertEqual(len(unique_subshapes(forma, "face")), 12)
        self.assertAlmostEqual(kernel.area(forma), 1200.0, delta=1200.0 * 0.001)
        self.assertAlmostEqual(kernel.volume(forma), 2000.0, delta=2000.0 * 0.001)

    def test_sew_mantos_apilados(self):
        doc = Document(name="sew-mantos")
        abajo = _manto(doc, 0.0, 20.0, nombre="abajo")
        arriba = _manto(doc, 20.0, 40.0, nombre="arriba")
        cosido = doc.add_feature(
            Feature(
                type="sew",
                name="cosido",
                inputs=[Ref(abajo.id, "body", "face"), Ref(arriba.id, "body", "face")],
            )
        )
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        forma = reporte[cosido.id].shape
        self.assertEqual(shape_kind(forma), "shell")
        self.assertAlmostEqual(kernel.area(forma), 3200.0, delta=3200.0 * 0.001)
        self.assertTrue(kernel.validate(forma))


GRID_BILINEAL = [[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0)], [(0.0, 10.0, 0.0), (10.0, 10.0, 0.0)]]
GRID_CUADRATICA = [[(x, y, x * y / 10.0) for y in (0.0, 5.0, 10.0)] for x in (0.0, 5.0, 10.0)]


def _bernstein_grado2(t):
    return ((1.0 - t) ** 2, 2.0 * t * (1.0 - t), t * t)


def _oraculo_superficie(grilla, u, v):
    """Oráculo independiente: suma de Bernstein (grado 2, clamped) en (u, v)."""
    bu = _bernstein_grado2(u)
    bv = _bernstein_grado2(v)
    x = y = z = 0.0
    for i in range(3):
        for j in range(3):
            peso = bu[i] * bv[j]
            punto = grilla[i][j]
            x += peso * punto[0]
            y += peso * punto[1]
            z += peso * punto[2]
    return (x, y, z)


def _oraculo_area(grilla, orden=8):
    """Área por Gauss 8×8 sobre el oráculo de Bernstein (diferencias centrales)."""
    try:
        import numpy
    except ImportError:
        raise AssertionError("numpy es necesario para el oráculo de área")
    nodos, cargas = numpy.polynomial.legendre.leggauss(orden)
    h = 1.0e-6
    total = 0.0
    for xi, wi in zip(nodos, cargas):
        u = 0.5 * (xi + 1.0)
        for eta, wj in zip(nodos, cargas):
            v = 0.5 * (eta + 1.0)
            pu0 = _oraculo_superficie(grilla, max(0.0, u - h), v)
            pu1 = _oraculo_superficie(grilla, min(1.0, u + h), v)
            pv0 = _oraculo_superficie(grilla, u, max(0.0, v - h))
            pv1 = _oraculo_superficie(grilla, u, min(1.0, v + h))
            du = [(pu1[eje] - pu0[eje]) / (min(1.0, u + h) - max(0.0, u - h)) for eje in range(3)]
            dv = [(pv1[eje] - pv0[eje]) / (min(1.0, v + h) - max(0.0, v - h)) for eje in range(3)]
            normal = (
                du[1] * dv[2] - du[2] * dv[1],
                du[2] * dv[0] - du[0] * dv[2],
                du[0] * dv[1] - du[1] * dv[0],
            )
            total += wi * wj * (normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2) ** 0.5
    return 0.25 * total


class SuperficieNurbsTest(unittest.TestCase):
    """S5: feature `nurbs_surface` y evaluación de superficies NURBS."""

    def _cara(self, grilla, grados, nombre="superficie"):
        doc = Document(name=nombre)
        params = {
            "control_points": [[list(punto) for punto in fila] for fila in grilla],
            "degree_u": grados[0],
            "degree_v": grados[1],
        }
        superficie = doc.add_feature(Feature(type="nurbs_surface", name=nombre, params=params))
        kernel = OccBackend()
        reporte = recompute(doc, kernel)
        return kernel, reporte[superficie.id].shape

    def test_bilineal_da_cara_de_100(self):
        kernel, forma = self._cara(GRID_BILINEAL, (1, 1), nombre="bilineal")
        self.assertEqual(shape_kind(forma), "face")
        self.assertAlmostEqual(kernel.area(forma), 100.0, delta=100.0 * 0.001)
        self.assertTrue(kernel.validate(forma))

    def test_cuadratica_coincide_con_oraculo(self):
        from hk3d.nurbs import nurbs_surface_eval

        for u, v in ((0.0, 0.0), (0.25, 0.75), (0.5, 0.5), (1.0, 1.0), (0.9, 0.1)):
            esperado = _oraculo_superficie(GRID_CUADRATICA, u, v)
            obtenido = nurbs_surface_eval(GRID_CUADRATICA, 2, 2, u, v)
            for eje in range(3):
                self.assertAlmostEqual(obtenido[eje], esperado[eje], places=6)
        kernel, forma = self._cara(GRID_CUADRATICA, (2, 2), nombre="cuadratica")
        oraculo = _oraculo_area(GRID_CUADRATICA)
        self.assertAlmostEqual(kernel.area(forma), oraculo, delta=oraculo * 0.02)
        self.assertTrue(kernel.validate(forma))

    def test_mover_punto_de_control_cambia_area(self):
        kernel, base = self._cara(GRID_CUADRATICA, (2, 2), nombre="base")
        movida = [list(fila) for fila in GRID_CUADRATICA]
        movida[1][1] = (5.0, 5.0, 10.0)
        kernel2, forma = self._cara(movida, (2, 2), nombre="movida")
        area_base = kernel.area(base)
        area_movida = kernel2.area(forma)
        self.assertGreater(abs(area_movida - area_base) / area_base, 0.01)

    def test_pocos_puntos_de_control(self):
        with self.assertRaises(Hk3dError) as contexto:
            self._cara(GRID_BILINEAL, (3, 1), nombre="invalida")
        self.assertIn("puntos de control", str(contexto.exception))


if __name__ == "__main__":
    unittest.main()
