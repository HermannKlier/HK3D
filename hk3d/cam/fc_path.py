# -*- coding: utf-8 -*-
"""S4 (M6): CAM con FreeCAD Path por subproceso (`freecadcmd`).

Regla de licencia (docs/CONVENCIONES.md §2): FreeCAD es LGPL-2.1+, así que
HK3D NO importa `FreeCAD` en ningún módulo de `hk3d/cam/`. Este módulo escribe
un script `.py`, lo ejecuta con `hk3d/paths.py::FREECAD_CMD` y recoge el
G-code que el script genera.

El script define:

- `Pieza` (`Part::Box`) con las dimensiones del material;
- `Contorno` (`Part::Feature`) con el polígono del perímetro a perfilar;
- `Job` (`Path::Feature`) con la pieza y el contorno enlazados;
- `Perfilado` (`Path::Feature`) con la operación de perfilado (varias pasadas
  de `stepdown` en Z, altura segura por encima de la pieza, avance `F` y
  husillo `S`).

El G-code sale de `Job.Path.toGCode()` y se escribe en el archivo pedido.

Depende de: `hk3d/paths.py` (`FREECAD_CMD`), `hk3d/core/errors.py` y
`hk3d/kernel/shapes.py` (`shape_bbox` para la variante por shape).
"""

import subprocess
from pathlib import Path

from .. import paths
from ..core.errors import Hk3dError

__all__ = [
    "CamError",
    "build_script",
    "generate_gcode",
    "generate_gcode_for_shape",
]

#: Herramienta por defecto (fresa plana de 6 mm).
DEFAULT_TOOL_DIAMETER_MM = 6.0
#: Avance de corte por defecto (mm/min).
DEFAULT_FEED_MM_MIN = 300.0
#: Avance de penetración (mm/min).
DEFAULT_PLUNGE_FEED_MM_MIN = 100.0
#: Velocidad de husillo por defecto (rpm).
DEFAULT_SPINDLE_RPM = 12000.0
#: Pasada vertical por defecto (mm).
DEFAULT_STEPDOWN_MM = 2.0
#: Margen de altura segura por encima de la pieza (mm).
DEFAULT_SAFE_MARGIN_MM = 5.0
#: Tiempo máximo de ejecución de `freecadcmd` (s).
DEFAULT_TIMEOUT_S = 180.0

#: Marca que el script imprime al terminar bien.
_OK_MARKER = "HK3D_CAM_OK"


class CamError(Hk3dError):
    """Falla el CAM por FreeCAD Path (binario ausente, código ≠ 0, sin G-code)."""

    def __init__(self, message, returncode=None, output=""):
        self.returncode = returncode
        self.output = output
        super().__init__(message)


_PLANTILLA = '''\
# -*- coding: utf-8 -*-
# Generado por HK3D — CAM con FreeCAD Path (perfilado exterior) bajo freecadcmd
import FreeCAD as App
import Part
import Path

L = {length!r}          # largo (eje X)
W = {width!r}           # ancho (eje Y)
H = {height!r}          # alto (eje Z)
TOOL_D = {tool_diameter!r}
FEED = {feed!r}
PLUNGE = {plunge_feed!r}
SPINDLE = {spindle!r}
STEPDOWN = {stepdown!r}
SAFE_Z = {safe_z!r}
GCODE_OUT = {gcode_out!r}

doc = App.newDocument({doc_name!r})
pieza = doc.addObject("Part::Box", "Pieza")
pieza.Length = L
pieza.Width = W
pieza.Height = H
doc.recompute()

# Contorno a perfilar: perímetro exterior desplazado medio radio de fresa.
r = TOOL_D / 2.0
vc = [
    App.Vector(-r, -r, 0.0),
    App.Vector(L + r, -r, 0.0),
    App.Vector(L + r, W + r, 0.0),
    App.Vector(-r, W + r, 0.0),
    App.Vector(-r, -r, 0.0),
]
contorno = doc.addObject("Part::Feature", "Contorno")
contorno.Shape = Part.makePolygon(vc)
doc.recompute()

# Job de Path: pieza + contorno + operación de perfilado.
job = doc.addObject("Path::Feature", "Job")
job.Label = "Path::Job"
job.addProperty("App::PropertyLink", "Base", "HK3D", "Pieza a mecanizar")
job.Base = pieza
job.addProperty("App::PropertyLink", "Contorno", "HK3D", "Contorno de perfilado")
job.Contorno = contorno
job.addProperty("App::PropertyString", "Operacion", "HK3D", "Operacion de mecanizado")
job.Operacion = "Perfilado"

cmds = [Path.Command("M3", {{"S": SPINDLE}}), Path.Command("G0", {{"Z": SAFE_Z}})]
niveles = []
z = H - STEPDOWN
while z > 0.0:
    niveles.append(z)
    z -= STEPDOWN
niveles.append(0.0)
for z in niveles:
    cmds.append(Path.Command("G0", {{"X": vc[0].x, "Y": vc[0].y}}))
    cmds.append(Path.Command("G1", {{"Z": z, "F": PLUNGE}}))
    cmds.append(Path.Command("G1", {{"X": vc[1].x, "Y": vc[1].y, "F": FEED}}))
    cmds.append(Path.Command("G1", {{"X": vc[2].x, "Y": vc[2].y}}))
    cmds.append(Path.Command("G1", {{"X": vc[3].x, "Y": vc[3].y}}))
    cmds.append(Path.Command("G1", {{"X": vc[0].x, "Y": vc[0].y}}))
    cmds.append(Path.Command("G0", {{"Z": SAFE_Z}}))
cmds.append(Path.Command("M5", {{}}))

perfilado = doc.addObject("Path::Feature", "Perfilado")
perfilado.Label = "Perfilado"
perfilado.Path = Path.Path(cmds)
job.Path = perfilado.Path
doc.recompute()

gcode = job.Path.toGCode()
with open(GCODE_OUT, "w") as fh:
    fh.write(gcode)
print("{marker} gcode=" + GCODE_OUT + " lineas=" + str(len(gcode.splitlines())))
'''


def build_script(
    length,
    width,
    height,
    gcode_path,
    tool_diameter=DEFAULT_TOOL_DIAMETER_MM,
    feed=DEFAULT_FEED_MM_MIN,
    plunge_feed=DEFAULT_PLUNGE_FEED_MM_MIN,
    spindle=DEFAULT_SPINDLE_RPM,
    stepdown=DEFAULT_STEPDOWN_MM,
    safe_margin=DEFAULT_SAFE_MARGIN_MM,
    doc_name="hk3d_cam",
):
    """Devuelve el texto del script de FreeCAD Path (pieza, contorno, Job, perfilado)."""
    alto = float(height)
    seguro = alto + float(safe_margin)
    return _PLANTILLA.format(
        length=float(length),
        width=float(width),
        height=alto,
        tool_diameter=float(tool_diameter),
        feed=float(feed),
        plunge_feed=float(plunge_feed),
        spindle=float(spindle),
        stepdown=float(stepdown),
        safe_z=seguro,
        gcode_out=str(Path(gcode_path).resolve()),
        doc_name=str(doc_name),
        marker=_OK_MARKER,
    )


def generate_gcode(
    gcode_path,
    length,
    width,
    height,
    tool_diameter=DEFAULT_TOOL_DIAMETER_MM,
    feed=DEFAULT_FEED_MM_MIN,
    plunge_feed=DEFAULT_PLUNGE_FEED_MM_MIN,
    spindle=DEFAULT_SPINDLE_RPM,
    stepdown=DEFAULT_STEPDOWN_MM,
    safe_margin=DEFAULT_SAFE_MARGIN_MM,
    timeout=DEFAULT_TIMEOUT_S,
):
    """Genera el G-code de perfilado de una pieza `length` x `width` x `height`.

    Escribe el script en el directorio de `gcode_path`, lo ejecuta con
    `paths.FREECAD_CMD` y devuelve la ruta del G-code. Lanza `CamError` (con la
    salida del proceso) si `freecadcmd` falla o no deja el G-code.
    """
    gcode_path = Path(gcode_path)
    gcode_path.parent.mkdir(parents=True, exist_ok=True)
    script_path = gcode_path.parent / ("_cam_%s.py" % gcode_path.stem)
    script_path.write_text(
        build_script(
            length,
            width,
            height,
            gcode_path,
            tool_diameter=tool_diameter,
            feed=feed,
            plunge_feed=plunge_feed,
            spindle=spindle,
            stepdown=stepdown,
            safe_margin=safe_margin,
        ),
        encoding="utf-8",
    )

    argv = [str(paths.FREECAD_CMD), str(script_path)]
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=float(timeout)
        )
    except FileNotFoundError:
        raise CamError(
            "no se encontró freecadcmd: %s (revisar hk3d/paths.py::FREECAD_CMD)"
            % paths.FREECAD_CMD
        )
    except subprocess.TimeoutExpired:
        raise CamError(
            "freecadcmd excedió el timeout de %s s al perfilado de %s"
            % (timeout, gcode_path.name)
        )
    salida = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0 or _OK_MARKER not in salida:
        raise CamError(
            "freecadcmd falló al generar el G-code de %s (código de salida %d):\n%s"
            % (gcode_path.name, proc.returncode, salida[-2000:]),
            returncode=proc.returncode,
            output=salida,
        )
    if not gcode_path.is_file() or gcode_path.stat().st_size == 0:
        raise CamError(
            "freecadcmd terminó con código 0 pero no escribió %s:\n%s"
            % (gcode_path, salida[-2000:]),
            returncode=proc.returncode,
            output=salida,
        )
    return gcode_path


def generate_gcode_for_shape(
    gcode_path,
    shape,
    tool_diameter=DEFAULT_TOOL_DIAMETER_MM,
    **kwargs
):
    """Igual que `generate_gcode` pero toma las dimensiones de la caja envolvente."""
    from ..kernel.shapes import shape_bbox

    xmin, ymin, zmin, xmax, ymax, zmax = shape_bbox(shape)
    return generate_gcode(
        gcode_path,
        xmax - xmin,
        ymax - ymin,
        zmax - zmin,
        tool_diameter=tool_diameter,
        **kwargs
    )
