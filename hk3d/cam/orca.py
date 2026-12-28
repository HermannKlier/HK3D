# -*- coding: utf-8 -*-
"""S3 (M6): OrcaSlicer por CLI — perfil de impresión → G-code.

Invoca el binario de OrcaSlicer como SUBPROCESO (nunca se enlaza ni se importa
nada de OrcaSlicer) para cortar un modelo `.stl` y devolver la ruta del
`.gcode` generado.

Perfiles: esta versión de OrcaSlicer (2.5.4) guarda los perfiles de fabricante
empaquetados en contenedores `.opc` binarios, no como JSON sueltos. Por eso
HK3D arma un perfil mínimo propio a partir de los valores por defecto que el
propio OrcaSlicer vuelca con `--export-settings - <modelo.stl>`:

- `hk3d_machine.json` (tipo `machine`): defaults del slicer con la cama
  agrandada a `bed_size` (300 x 300 x 300 mm por defecto); el default del
  slicer (200 x 200 x 100) no admite la viga de 254 mm.
- `hk3d_process.json` (tipo `process`): extrusión absoluta
  (`use_relative_e_distances = 0`) y `layer_gcode = "G92 E0"`.

Comando que funciona (verificado con OrcaSlicer 2.5.4; esta versión NO tiene
`--export-gcode`, el G-code sale con `--slice 0 --outputdir <dir>`):

    OrcaSlicer --slice 0 --outputdir <dir> \
        --load-settings "<machine.json>;<process.json>" <modelo.stl>

Depende de: `hk3d/core/errors.py` (base de `SlicerError`). Python ≥ 3.9.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from ..core.errors import Hk3dError

__all__ = [
    "DEFAULT_BED_HEIGHT_MM",
    "DEFAULT_BED_MM",
    "DEFAULT_ORCASLICER_BIN",
    "SlicerError",
    "build_profiles",
    "orcaslicer_bin",
    "slice_model",
    "write_profiles",
]

#: Binario de OrcaSlicer en macOS; se sobreescribe con `HK3D_ORCASLICER_BIN`.
DEFAULT_ORCASLICER_BIN = "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"

#: Cama por defecto del perfil generado (mm): el default del slicer no admite
#: la viga 254 x 25.4 x 25.4.
DEFAULT_BED_MM = (300.0, 300.0)
#: Altura máxima de impresión por defecto del perfil generado (mm).
DEFAULT_BED_HEIGHT_MM = 300.0

#: Claves del volcado `--export-settings` que identifican al proyecto y que el
#: lector de presets rechaza ("from project unsupported").
_PROJECT_KEYS = (
    "from",
    "type",
    "version",
    "name",
    "instantiation",
    "printer_settings_id",
    "print_settings_id",
    "filament_settings_id",
    "setting_id",
)


class SlicerError(Hk3dError):
    """Falla el corte con OrcaSlicer (binario ausente, código ≠ 0, sin G-code)."""

    def __init__(self, message, returncode=None, output=""):
        self.returncode = returncode
        self.output = output
        super().__init__(message)


def orcaslicer_bin():
    """Ruta del binario de OrcaSlicer (`HK3D_ORCASLICER_BIN` o el default)."""
    return os.environ.get("HK3D_ORCASLICER_BIN") or DEFAULT_ORCASLICER_BIN


def _require_bin(binario):
    """Valida que el binario exista; si falta, `SlicerError` lo nombra."""
    if not os.path.isfile(binario):
        raise SlicerError(
            "no se encontró el binario de OrcaSlicer: %s "
            "(instalar OrcaSlicer o definir HK3D_ORCASLICER_BIN)" % binario
        )
    return binario


def _run(argv, timeout, accion):
    """Ejecuta un subproceso del slicer y devuelve `CompletedProcess`."""
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=float(timeout)
        )
    except FileNotFoundError:
        raise SlicerError(
            "no se encontró el binario de OrcaSlicer: %s (al %s)" % (argv[0], accion)
        )
    except subprocess.TimeoutExpired:
        raise SlicerError(
            "OrcaSlicer excedió el timeout de %s s al %s" % (timeout, accion)
        )
    return proc


def _output(proc):
    """Salida combinada (stdout + stderr) de un proceso del slicer."""
    return ((proc.stdout or "") + (proc.stderr or "")).strip()


def default_settings(binario, model_path, timeout=180):
    """Valores por defecto del slicer volcados con `--export-settings -`."""
    proc = _run(
        [str(binario), "--export-settings", "-", str(model_path)],
        timeout,
        "volcar los ajustes por defecto",
    )
    salida = (proc.stdout or "").strip()
    if proc.returncode != 0 or not salida:
        raise SlicerError(
            "OrcaSlicer no volcó los ajustes por defecto (código de salida %d):\n%s"
            % (proc.returncode, _output(proc)[-2000:]),
            returncode=proc.returncode,
            output=_output(proc),
        )
    try:
        return json.loads(salida)
    except ValueError as exc:
        raise SlicerError(
            "no se pudo leer el JSON de `--export-settings` (%s): %s"
            % (exc, salida[-500:])
        )


def build_profiles(settings, bed=DEFAULT_BED_MM, bed_height=DEFAULT_BED_HEIGHT_MM):
    """Arma los presets `machine` y `process` a partir de un volcado de ajustes.

    Devuelve `(machine_dict, process_dict)` listos para escribir como JSON y
    pasar a `--load-settings`.
    """
    base = {}
    for key, value in dict(settings).items():
        if key not in _PROJECT_KEYS:
            base[key] = value
    ancho, fondo = float(bed[0]), float(bed[1])
    machine = dict(base)
    machine.update(
        {
            "type": "machine",
            "name": "HK3D Machine",
            "from": "system",
            "instantiation": "true",
            "printable_area": [
                "0x0",
                "%gx0" % ancho,
                "%gx%g" % (ancho, fondo),
                "0x%g" % fondo,
            ],
            "printable_height": "%g" % float(bed_height),
        }
    )
    process = {
        "type": "process",
        "name": "HK3D Process",
        "from": "system",
        "instantiation": "true",
        # extrusión absoluta: evita la pérdida de precisión de E relativo
        "use_relative_e_distances": "0",
        "layer_gcode": "G92 E0",
        "before_layer_change_gcode": ";BEFORE_LAYER_CHANGE\n;[layer_z]",
    }
    return machine, process


def write_profiles(
    directory,
    settings=None,
    model_path=None,
    binario=None,
    bed=DEFAULT_BED_MM,
    bed_height=DEFAULT_BED_HEIGHT_MM,
    timeout=180,
):
    """Escribe `hk3d_machine.json` y `hk3d_process.json` en `directory`.

    Si no se pasan `settings`, se vuelcan con `--export-settings -` usando
    `binario` y `model_path`. Devuelve `(machine_path, process_path)`.
    """
    binario = binario or orcaslicer_bin()
    _require_bin(binario)
    if settings is None:
        if model_path is None:
            raise SlicerError("hacen falta `settings` o `model_path` para armar el perfil")
        settings = default_settings(binario, model_path, timeout=timeout)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    machine, process = build_profiles(settings, bed=bed, bed_height=bed_height)
    machine_path = directory / "hk3d_machine.json"
    process_path = directory / "hk3d_process.json"
    machine_path.write_text(json.dumps(machine, indent=1), encoding="utf-8")
    process_path.write_text(json.dumps(process, indent=1), encoding="utf-8")
    return machine_path, process_path


def slice_model(
    model_path,
    out_dir=None,
    machine_profile=None,
    process_profile=None,
    filament_profile=None,
    bed=DEFAULT_BED_MM,
    bed_height=DEFAULT_BED_HEIGHT_MM,
    timeout=900,
):
    """Corta `model_path` con OrcaSlicer y devuelve la ruta del `.gcode`.

    - `out_dir`: directorio de salida (si es `None`, uno temporal nuevo).
    - `machine_profile` / `process_profile` / `filament_profile`: presets JSON
      explícitos; si faltan, HK3D genera los mínimos con `write_profiles`.
    - `bed` / `bed_height`: cama del perfil generado (mm).
    Lanza `SlicerError` (con la salida del proceso) si el slicer falla o no deja
    ningún `.gcode`.
    """
    binario = orcaslicer_bin()
    _require_bin(binario)
    model_path = Path(model_path)
    if not model_path.is_file():
        raise SlicerError("no existe el modelo a cortar: %s" % model_path)
    if out_dir is None:
        out_dir = tempfile.mkdtemp(prefix="hk3d-orca-")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if machine_profile is None or process_profile is None:
        generado_machine, generado_process = write_profiles(
            out_dir, model_path=model_path, binario=binario, bed=bed,
            bed_height=bed_height,
        )
    else:
        generado_machine, generado_process = None, None
    machine = Path(machine_profile) if machine_profile else generado_machine
    process = Path(process_profile) if process_profile else generado_process
    if not machine.is_file() or not process.is_file():
        raise SlicerError(
            "faltan los perfiles de OrcaSlicer: machine=%s process=%s"
            % (machine, process)
        )

    argv = [
        str(binario),
        "--slice",
        "0",
        "--outputdir",
        str(out_dir),
        "--load-settings",
        "%s;%s" % (machine, process),
    ]
    if filament_profile:
        filament = Path(filament_profile)
        if not filament.is_file():
            raise SlicerError("no existe el perfil de filamento: %s" % filament)
        argv.extend(["--load-filaments", str(filament)])
    argv.append(str(model_path))

    existentes = {p: p.stat().st_mtime for p in out_dir.glob("*.gcode")}
    proc = _run(argv, timeout, "cortar %s" % model_path.name)
    salida = _output(proc)
    if proc.returncode != 0:
        raise SlicerError(
            "OrcaSlicer falló al cortar %s (código de salida %d):\n%s"
            % (model_path.name, proc.returncode, salida[-2000:]),
            returncode=proc.returncode,
            output=salida,
        )

    generados = [
        p for p in out_dir.glob("*.gcode")
        if p.stat().st_size > 0
        and (p not in existentes or p.stat().st_mtime > existentes[p])
    ]
    if not generados:
        raise SlicerError(
            "OrcaSlicer terminó con código 0 pero no escribió ningún .gcode en %s:\n%s"
            % (out_dir, salida[-2000:]),
            returncode=proc.returncode,
            output=salida,
        )
    generados.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return generados[0]
