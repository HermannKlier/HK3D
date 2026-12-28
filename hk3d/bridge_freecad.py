# -*- coding: utf-8 -*-
"""Bridge con FreeCAD headless.

El `python` del bundle de FreeCAD no expone el módulo `FreeCAD`; el canal
correcto es ejecutar scripts con `freecadcmd` (proceso aparte, sin GUI).
HK3D genera el script con parámetros, lo corre y verifica el resultado.
"""

import subprocess
from pathlib import Path

from .paths import FREECAD_CMD

# Plantilla del script de geometría paramétrica (viga de sección rectangular).
# $TOKENS se reemplazan con string.Template antes de ejecutar.
_PLANTILLA_VIGA = '''\
# -*- coding: utf-8 -*-
# Generado por HK3D — geometría de viga rectangular bajo freecadcmd
import FreeCAD as App
import Part

L = $L          # largo (eje X)
W = $W          # ancho (eje Y)
H = $H          # alto (eje Z)
STEP_OUT = r"$STEP_OUT"

doc = App.newDocument("hk3d")
box = doc.addObject("Part::Box", "Viga")
box.Length = L
box.Width = W
box.Height = H
doc.recompute()
solid = box.Shape
solid.exportStep(STEP_OUT)
print("HK3D_STEP_OK vol_mm3=%.1f" % solid.Volume)
'''


def generar_viga(largo, ancho, alto, step_out):
    """Genera la viga con FreeCAD headless y exporta STEP.

    Devuelve (volumen_mm3, step_path). Falla si FreeCAD no reporta el marcador.
    """
    step_out = Path(step_out)
    step_out.parent.mkdir(parents=True, exist_ok=True)

    script_txt = _PLANTILLA_VIGA
    for token, valor in (
        ("$L", repr(float(largo))),
        ("$W", repr(float(ancho))),
        ("$H", repr(float(alto))),
        ("$STEP_OUT", str(step_out.resolve())),
    ):
        script_txt = script_txt.replace(token, valor)

    script_path = step_out.parent / ("_gen_" + step_out.stem + ".py")
    script_path.write_text(script_txt, encoding="utf-8")

    proc = subprocess.run(
        [str(FREECAD_CMD), str(script_path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    salida = proc.stdout + proc.stderr
    if proc.returncode != 0 or "HK3D_STEP_OK" not in salida:
        raise RuntimeError(
            "FreeCAD falló generando la viga (rc=%d). Salida:\n%s"
            % (proc.returncode, salida[-2000:])
        )

    volumen = None
    for linea in salida.splitlines():
        if linea.startswith("HK3D_STEP_OK"):
            volumen = float(linea.split("vol_mm3=")[1])
            break
    if not step_out.exists():
        raise RuntimeError("FreeCAD corrió pero no escribió %s" % step_out)
    return volumen, step_out
