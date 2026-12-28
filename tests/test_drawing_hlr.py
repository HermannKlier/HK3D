# -*- coding: utf-8 -*-
"""Tests de S5 (M6): planos técnicos con HLR de OCCT a SVG/PDF.

Criterios observables:
- el plano de la viga 254 x 25.4 x 25.4 genera un SVG con tres vistas
  (frente, planta, perfil), aristas visibles no vacías y las tres cotas
  254 / 25.4 / 25.4 mm (±0.01) con su texto;
- el PDF existe, no está vacío y tiene la misma cantidad de vistas;
- el SVG es XML bien formado;
- las aristas ocultas van en una capa distinta de las visibles.

Depende de: hk3d/drawing/hlr.py, hk3d/kernel/occ.py.
"""

import os
import re
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

from hk3d.drawing import hlr
from hk3d.kernel.occ import OccBackend

SVG_NS = "{http://www.w3.org/2000/svg}"

#: Dimensiones de la viga (mm).
BEAM_LENGTH = 254.0
BEAM_WIDTH = 25.4
BEAM_HEIGHT = 25.4


def _tag(element):
    """Nombre local de la etiqueta, sin namespace."""
    return element.tag.split("}")[-1]


def _classes(element):
    return (element.get("class") or "").split()


class TestHlrDrawing(unittest.TestCase):
    """S5: HLR de OCCT → SVG/PDF con vistas ortográficas y cotas."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hk3d-drawing-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        kernel = OccBackend()
        self.shape = kernel.make_box(BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT)

    def _export(self):
        svg_path = os.path.join(self.tmp, "viga.svg")
        pdf_path = os.path.join(self.tmp, "viga.pdf")
        result = hlr.export_drawing(self.shape, svg_path, pdf_path=pdf_path)
        return svg_path, pdf_path, result

    def test_svg_es_xml_bien_formado_con_tres_vistas(self):
        """El SVG se abre como XML bien formado y tiene tres vistas."""
        svg_path, _, _ = self._export()
        self.assertTrue(os.path.isfile(svg_path), "no se escribió el SVG")
        tree = ET.parse(svg_path)
        root = tree.getroot()
        self.assertEqual(_tag(root), "svg")

        views = [e for e in root.iter() if "view" in _classes(e)]
        self.assertEqual(len(views), 3, "se esperaban 3 vistas, hay %d" % len(views))
        nombres = sorted(v.get("data-view") for v in views)
        self.assertEqual(nombres, ["front", "side", "top"])

    def test_aristas_visibles_no_vacias_y_ocultas_en_otra_capa(self):
        """Cada vista tiene aristas visibles y una capa de ocultas distinta."""
        svg_path, _, _ = self._export()
        root = ET.parse(svg_path).getroot()
        views = [e for e in root.iter() if "view" in _classes(e)]
        for view in views:
            capas_visibles = [e for e in view.iter() if "visible" in _classes(e)]
            capas_ocultas = [e for e in view.iter() if "hidden" in _classes(e)]
            self.assertTrue(capas_visibles, "vista %s sin capa visible" % view.get("data-view"))
            self.assertTrue(capas_ocultas, "vista %s sin capa oculta" % view.get("data-view"))

            visible = capas_visibles[0]
            oculta = capas_ocultas[0]
            self.assertNotEqual(
                visible.get("id"), oculta.get("id"),
                "visibles y ocultas comparten capa en %s" % view.get("data-view"),
            )
            self.assertIn("visible", visible.get("id"))
            self.assertIn("hidden", oculta.get("id"))

            paths = [e for e in visible.iter() if _tag(e) == "path"]
            self.assertTrue(paths, "vista %s sin path de aristas visibles" % view.get("data-view"))
            datos = " ".join(p.get("d") or "" for p in paths)
            self.assertTrue(
                re.search(r"M\s*-?[0-9.]+\s*-?[0-9.]+", datos),
                "vista %s con path visible sin coordenadas" % view.get("data-view"),
            )

    def test_aristas_ocultas_en_capa_propia_a_nivel_global(self):
        """Los elementos ocultos se distinguen de los visibles por clase."""
        svg_path, _, _ = self._export()
        root = ET.parse(svg_path).getroot()
        visibles = [e for e in root.iter() if "visible" in _classes(e)]
        ocultas = [e for e in root.iter() if "hidden" in _classes(e)]
        self.assertEqual(len(visibles), 3)
        self.assertEqual(len(ocultas), 3)
        for e in ocultas:
            self.assertNotIn("visible", _classes(e))

    def test_cotas_de_caja_envolvente_con_texto(self):
        """El plano acota 254 / 25.4 / 25.4 mm (±0.01) con su texto."""
        svg_path, _, _ = self._export()
        root = ET.parse(svg_path).getroot()
        textos = [e for e in root.iter() if _tag(e) == "text" and "dimension" in _classes(e)]
        self.assertTrue(textos, "el plano no tiene cotas")
        valores = []
        for texto in textos:
            contenido = "".join(texto.itertext()).strip()
            self.assertIn("mm", contenido, "cota sin unidad: %r" % contenido)
            match = re.search(r"-?[0-9.]+", contenido)
            self.assertTrue(match, "cota sin número: %r" % contenido)
            valores.append(float(match.group(0)))
        esperadas = sorted([BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT])
        obtenidas = sorted(valores)
        self.assertEqual(len(obtenidas), 3, "se esperaban 3 cotas, hay %r" % (obtenidas,))
        for obtenida, esperada in zip(obtenidas, esperadas):
            self.assertAlmostEqual(
                obtenida, esperada, delta=0.01,
                msg="cota %.3f != %.3f" % (obtenida, esperada),
            )

    def test_escala_impresa(self):
        """El plano declara la escala usada."""
        svg_path, _, _ = self._export()
        root = ET.parse(svg_path).getroot()
        escalas = [e for e in root.iter() if "scale" in _classes(e)]
        self.assertTrue(escalas, "el plano no declara escala")
        texto = "".join(escalas[0].itertext())
        self.assertIn("Escala", texto)

    def test_pdf_existe_no_vacio_y_misma_cantidad_de_vistas(self):
        """El PDF existe, no está vacío y tiene las mismas tres vistas."""
        _, pdf_path, _ = self._export()
        self.assertTrue(os.path.isfile(pdf_path), "no se escribió el PDF")
        size = os.path.getsize(pdf_path)
        self.assertGreater(size, 0, "el PDF está vacío")
        with open(pdf_path, "rb") as fh:
            data = fh.read()
        self.assertTrue(data.startswith(b"%PDF"), "el PDF no empieza con %PDF")
        self.assertIn(b"%%EOF", data[-32:], "al PDF le falta %%EOF")
        self.assertEqual(
            data.count(b"HK3D-VIEW"), 3,
            "el PDF no tiene las 3 vistas del SVG (%d)" % data.count(b"HK3D-VIEW"),
        )

    def test_export_sin_pdf(self):
        """El export puede pedir solo SVG (sin PDF)."""
        svg_path = os.path.join(self.tmp, "solo.svg")
        result = hlr.export_drawing(self.shape, svg_path)
        self.assertTrue(os.path.isfile(svg_path))
        self.assertIsNone(result.get("pdf"))

    def test_project_edges_separa_visibles_y_ocultas(self):
        """`project_edges` devuelve polilíneas visibles y ocultas no vacías."""
        proyeccion = hlr.project_edges(self.shape, (0.0, -1.0, 0.0), (1.0, 0.0, 0.0))
        self.assertTrue(proyeccion["visible"], "sin aristas visibles")
        self.assertTrue(proyeccion["hidden"], "sin aristas ocultas")
        for polilinea in proyeccion["visible"]:
            self.assertGreaterEqual(len(polilinea), 2)
            for punto in polilinea:
                self.assertEqual(len(punto), 2)


if __name__ == "__main__":
    unittest.main()
