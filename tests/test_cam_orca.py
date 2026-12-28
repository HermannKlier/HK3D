# -*- coding: utf-8 -*-
"""Tests de S3 (M6): OrcaSlicer por CLI (perfil → G-code).

Criterios observables:
- el binario de OrcaSlicer está instalado; si falta, el test FALLA nombrando el
  binario faltante (no se permite `skip`);
- para la viga 254 x 25.4 x 25.4 el `.gcode` generado no está vacío, tiene
  movimientos `G1` con X/Y/Z, extrusión `E`, cambios de capa `;LAYER_CHANGE` y
  una altura total igual a la altura de la pieza (25.4 ±0.2 mm);
- si el slicer falla, se lanza `SlicerError` con la salida de error.

Depende de: hk3d/cam/orca.py, hk3d/kernel/occ.py.
"""

import os
import re
import shutil
import struct
import tempfile
import unittest

from hk3d.cam import orca
from hk3d.kernel.occ import OccBackend

#: Dimensiones de la viga M1/M3 (mm).
BEAM_LENGTH = 254.0
BEAM_WIDTH = 25.4
BEAM_HEIGHT = 25.4


def write_binary_stl(path, tessellation):
    """Escribe una teselación (`Tessellation`) como STL binario."""
    with open(path, "wb") as fh:
        fh.write(b"HK3D viga 254x25.4x25.4".ljust(80, b" "))
        fh.write(struct.pack("<I", len(tessellation.triangles)))
        for a, b, c in tessellation.triangles:
            fh.write(struct.pack("<3f", 0.0, 0.0, 0.0))
            for index in (a, b, c):
                x, y, z = tessellation.vertices[index]
                fh.write(struct.pack("<3f", float(x), float(y), float(z)))
            fh.write(struct.pack("<H", 0))


def beam_stl(directory):
    """STL binario de la viga 254 x 25.4 x 25.4 en `directory`."""
    kernel = OccBackend()
    shape = kernel.make_box(BEAM_LENGTH, BEAM_WIDTH, BEAM_HEIGHT)
    tessellation = kernel.tessellate(shape)
    path = os.path.join(directory, "viga_m6.stl")
    write_binary_stl(path, tessellation)
    return path


def parse_gcode(text):
    """Métricas del G-code: movimientos G1, extrusión y altura máxima extruida."""
    stats = {
        "g1": 0,
        "g1_x": 0,
        "g1_y": 0,
        "g1_z": 0,
        "extrusion": 0,
        "layer_changes": 0,
        "max_extrusion_z": 0.0,
    }
    z = 0.0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == ";LAYER_CHANGE":
            stats["layer_changes"] += 1
            continue
        if not (stripped.startswith("G1 ") or stripped.startswith("G1)")):
            continue
        stats["g1"] += 1
        match_z = re.search(r"\bZ(-?[0-9.]+)", stripped)
        if match_z:
            z = float(match_z.group(1))
            stats["g1_z"] += 1
        if re.search(r"\bX(-?[0-9.]+)", stripped):
            stats["g1_x"] += 1
        if re.search(r"\bY(-?[0-9.]+)", stripped):
            stats["g1_y"] += 1
        match_e = re.search(r"\bE(-?[0-9.]+)", stripped)
        if match_e and float(match_e.group(1)) > 0.0:
            stats["extrusion"] += 1
            stats["max_extrusion_z"] = max(stats["max_extrusion_z"], z)
    return stats


class TestOrcaSlicer(unittest.TestCase):
    """S3: perfil → G-code de la viga con OrcaSlicer por subproceso."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hk3d-orca-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_binario_instalado(self):
        """Si falta el binario el test falla nombrando la ruta faltante."""
        binario = orca.orcaslicer_bin()
        if not os.path.isfile(binario):
            self.fail(
                "falta el binario de OrcaSlicer: %s (instalar OrcaSlicer o "
                "definir HK3D_ORCASLICER_BIN)" % binario
            )

    def test_slice_viga_genera_gcode(self):
        """La viga 254x25.4x25.4 genera un G-code completo y a altura exacta."""
        binario = orca.orcaslicer_bin()
        if not os.path.isfile(binario):
            self.fail(
                "falta el binario de OrcaSlicer: %s (instalar OrcaSlicer o "
                "definir HK3D_ORCASLICER_BIN)" % binario
            )
        stl_path = beam_stl(self.tmp)
        gcode_path = orca.slice_model(stl_path, self.tmp)

        self.assertTrue(os.path.isfile(gcode_path), "no se generó el G-code")
        self.assertGreater(os.path.getsize(gcode_path), 0, "el G-code está vacío")
        with open(gcode_path, "r", errors="replace") as fh:
            text = fh.read()

        stats = parse_gcode(text)
        self.assertGreater(stats["g1"], 0, "sin movimientos G1")
        self.assertGreater(stats["g1_x"], 0, "sin G1 con coordenada X")
        self.assertGreater(stats["g1_y"], 0, "sin G1 con coordenada Y")
        self.assertGreater(stats["g1_z"], 0, "sin G1 con coordenada Z")
        self.assertGreater(stats["extrusion"], 0, "sin extrusión E")
        self.assertGreater(stats["layer_changes"], 0, "sin cambios de capa ;LAYER_CHANGE")
        self.assertAlmostEqual(
            stats["max_extrusion_z"], BEAM_HEIGHT, delta=0.2,
            msg="altura total extruida %.3f != %.1f" % (stats["max_extrusion_z"], BEAM_HEIGHT),
        )

    def test_falla_lanza_slicer_error_con_salida(self):
        """Un STL ilegible hace fallar el slicer → SlicerError con la salida."""
        binario = orca.orcaslicer_bin()
        if not os.path.isfile(binario):
            self.fail(
                "falta el binario de OrcaSlicer: %s (instalar OrcaSlicer o "
                "definir HK3D_ORCASLICER_BIN)" % binario
            )
        bad = os.path.join(self.tmp, "roto.stl")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("esto no es un stl\n")
        with self.assertRaises(orca.SlicerError) as ctx:
            orca.slice_model(bad, self.tmp)
        mensaje = str(ctx.exception)
        self.assertIn("roto.stl", mensaje)

    def test_binario_inexistente_lanza_slicer_error(self):
        """Con HK3D_ORCASLICER_BIN inexistente se lanza SlicerError con la ruta."""
        original = os.environ.get("HK3D_ORCASLICER_BIN")
        os.environ["HK3D_ORCASLICER_BIN"] = os.path.join(self.tmp, "no_existe_orca")
        try:
            self.assertEqual(
                orca.orcaslicer_bin(), os.path.join(self.tmp, "no_existe_orca")
            )
            stl_path = beam_stl(self.tmp)
            with self.assertRaises(orca.SlicerError) as ctx:
                orca.slice_model(stl_path, self.tmp)
            self.assertIn("no_existe_orca", str(ctx.exception))
        finally:
            if original is None:
                os.environ.pop("HK3D_ORCASLICER_BIN", None)
            else:
                os.environ["HK3D_ORCASLICER_BIN"] = original


if __name__ == "__main__":
    unittest.main()
