# HK3D M9 — Dibujo libre en el croquis (línea, polilínea, círculo, arco)

Feature: herramientas de dibujo por mouse en el panel de croquis de la UI (M4) para
dibujar cualquier figura, no sólo rectángulos: línea, polilínea con cierre, círculo
y arco, con enganche (snap) a puntos existentes y deshacer el último trazo.

Alcance M9: `hk3d/ui/sketcher.py` (herramientas nuevas + slots), `hk3d/ui/app.py`
(menú Croquis → Herramienta) y `tests/test_ui_sketcher_draw.py`.

Fuera de alcance M9: edición de vértices arrastrando (drag), cotas por diámetro/ángulo
desde la UI (ya existen como slots), splines por mouse, recorte/extensión de líneas,
extrusión de contornos con huecos (varios contornos cerrados).

## Specs

- **S1 — Herramienta Línea**: con `set_tool("line")` dos clics en el lienzo crean
  una `Line` entre dos puntos nuevos (`draw_line(x0, y0, x1, y1)`). Criterio: dos
  clics agregan 2 puntos y 1 línea; la línea referencia los ids de esos puntos.
- **S2 — Polilínea con cierre**: con `set_tool("polyline")` cada clic agrega un punto
  y una línea desde el anterior; `close_polyline()` cierra el contorno reutilizando
  el id del primer punto (conectividad por id, no por casualidad geométrica).
  Criterio: un triángulo por polilínea + cierre forma un contorno cerrado, el croquis
  resuelve, `sketch_profile(doc, fid)` devuelve 3 vértices y el `extrude` del croquis
  da volumen = área del triángulo × profundidad (±0,01 mm³).
- **S3 — Círculo y arco**: con `set_tool("circle")` el primer clic da el centro y el
  segundo el radio (distancia centro-punto); con `set_tool("arc")` tres clics dan
  centro, inicio y fin (el fin se proyecta al mismo radio del inicio para que el arco
  sea consistente). Criterio: el círculo creado tiene radio = distancia entre clics
  (±1e-9) y su perfil tiene 64 vértices; el arco referencia centro/inicio/fin y el
  croquis resuelve con residual ≤ 1e-9.
- **S4 — Snap a puntos existentes y deshacer**: un clic a ≤ `POINT_PICK_PX` píxeles
  de un punto existente reutiliza su id (no crea un punto nuevo) en línea, polilínea
  y arco; `undo_last()` elimina la última entidad y los puntos que quedan huérfanos.
  Criterio: clic cerca del extremo de una línea existente no agrega puntos y la línea
  nueva comparte el id; `undo_last()` deja el croquis como antes del último trazo.

## Tasks

| ID | Spec | Ruta | Commit |
| --- | --- | --- | --- |
| T1 | — | Crear este documento de feature | — |
| T2 | S1 | `hk3d/ui/sketcher.py`: `TOOLS`/`TOOL_LABELS` + `_on_canvas_click` + `draw_line` | — |
| T3 | S2 | `hk3d/ui/sketcher.py`: `polyline` + `close_polyline` | — |
| T4 | S3 | `hk3d/ui/sketcher.py`: `circle` + `arc` por clics | — |
| T5 | S4 | `hk3d/ui/sketcher.py`: snap `_snap_point` + `undo_last` | — |
| T6 | S1-S4 | `tests/test_ui_sketcher_draw.py` | — |
| T7 | — | `hk3d/ui/app.py`: menú Croquis → Herramienta (línea, polilínea, círculo, arco) + Cerrar polilínea | — |

## Log

- **L1** (usuario, verbatim): "pero no entiendo, yo no solo quiero hacer vigas, quiero hacer cualquier tipo de figura"
- **L2** (decisión/plan): la UI de M4 sólo traía la herramienta Rectángulo (el modelo ya soportaba
  líneas, círculos, arcos y splines pero sin herramienta de mouse). Se agregan las herramientas de
  dibujo libre sobre el mismo panel y los mismos slots (`add_point`/`add_line`/`add_circle`/`add_arc`),
  reutilizando `sketch_profile` de M3 (contorno cerrado de líneas; círculo → 64 segmentos).
- **L3** (padre, implementación): `hk3d/ui/sketcher.py` — `TOOLS` ahora incluye `line`, `polyline`,
  `circle`, `arc`; `_on_canvas_click` despacha a `draw_line` (2 clics), `draw_circle` (centro + radio
  por distancia), `draw_arc` (3 clics, el fin se proyecta al radio del inicio), `polyline_click` +
  `close_polyline` (cierre reutilizando el id del primer punto); snap `_snap_point` a ≤ `POINT_PICK_PX`
  píxeles con `_point_for_click`; `undo_last()` borra la última entidad y los puntos huérfanos;
  `_SketchCanvas.doubleClicked` (doble clic cierra la polilínea). `hk3d/ui/app.py`: submenú
  **Croquis → Herramienta de dibujo** (Rectángulo/Línea/Polilínea/Círculo/Arco) + Cerrar polilínea +
  Deshacer último trazo.
- **L4** (padre, evidencia): `tests/test_ui_sketcher_draw.py` → `Ran 8 tests OK`: triángulo 30×40 por
  polilínea + cierre → `sketch_profile` 3 vértices → extrude 10 mm → 6000.0 mm³; círculo r=10 →
  perfil de 64 vértices → extrude 5 mm ≈ π·10²·5 (±1 %); arco por 3 clics; snap reutiliza el punto
  (3 puntos en vez de 4); `undo_last` deja 1 línea y 2 puntos. Suite completa: `discover -s tests`
  → `Ran 436 tests OK`. **M9 VEREDICTO: OK (S1–S4).**
