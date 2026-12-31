# HK3D M13 — UI de croquis estilo Fusion: barra de iconos, redondeo, vista 3D y selección de planos

Reemplaza el selector único «Herramienta: [combo]» por una barra de iconos agrupada
(Crear / Modificar / Restricciones), agrega el **redondeo (fillet) de croquis** que
faltaba como operación de geometría, y lleva al viewport la **selección de planos de
croquis** (cuadrantes XY/XZ/YZ) y el **cubo de vistas**, como en Fusion 360.

## Specs

- **S1 — Barra de herramientas con iconos agrupados** (`hk3d/ui/sketcher.py`):
  `TOOL_GROUPS` (pública, un dict ordenado `{"crear": (...), "modificar": (...),
  "restricciones": (...)}`) particiona exactamente `TOOLS`:
  - `crear`: `select, line, polyline, rectangle, rect3, circle, arc, polygon, slot,
    spline, ellipse, point`
  - `modificar`: `trim, offset, mirror, fillet`
  - `restricciones`: `coincident, horizontal, vertical, distance, dimension`
  `SketchPanel` construye `panel.tool_buttons` (`{name: QToolButton}`, `panel.tool_groups`
  con los nombres por grupo) con: icono `QIcon` no nulo (24×24, dibujado con QPainter,
  sin archivos de assets), texto de tooltip = `TOOL_LABELS[name]`, `checkable=True` y
  exclusividad por grupo activo. Clic en `panel.tool_buttons["line"]` deja
  `panel.tool == "line"`, `panel.tool_combo.currentData() == "line"`, ese botón
  `isChecked()` y los demás `not isChecked()`. El combo existente sigue funcionando
  (`set_tool` lo sincroniza) y la etiqueta `TOOL_LABELS["fillet"] == "Redondeo"`.
  Test: `tests/test_ui_sketcher_bar.py`.

- **S2 — Redondeo (fillet) de croquis**: `hk3d/sketch/fillet.py` expone
  `fillet_corner(points, line_a, line_b, radius)` con `points = {id: (x, y)}`, dos
  `Line` que comparten un vértice (`line_a.p2 == line_b.p1` o equivalente, debe existir
  un punto en común) y `radius > 0`. Devuelve un dict con `center`, `tangent_a`,
  `tangent_b`, `trimmed_a` (extremo nuevo de la línea A), `trimmed_b`, `distance` (t)
  y calcula: `t = r / tan(θ/2)`, tangentes sobre cada semirrecta desde el vértice común,
  centro sobre la bisectriz a `r / sin(θ/2)`. Errores (`Hk3dError`): radio ≤ 0, líneas
  sin vértice común, líneas colineales/antiparalelas (θ ∈ {0, π}), y `t` mayor que
  cualquiera de los dos brazos («radio demasiado grande»). Criterios observables:
  - cuadrado 20×20 con esquina inferior izquierda redondeada r=5: `tangent_a == (5, 0)`,
    `tangent_b == (0, 5)`, `center == (5, 5)` (±1e-9), `t == 5.0`;
  - `SketchPanel.add_fillet(line_a_id, line_b_id, radius=None)` (radio de
    `panel.fillet_radius`, 5.0 mm por defecto) crea los puntos de tangencia y el centro,
    agrega la `Arc` (centro → tangentes), recorta los extremos de las dos líneas hasta
    los puntos de tangencia y suma las restricciones `radius` y `tangent` (arco-línea);
    `solve()` converge. (S6 agrega las `Arc` a `closed_loops`, así que el contorno
    redondeado también cierra como perfil.)
  - `TOOLS` incluye `"fillet"`; la herramienta del mouse pide dos clics sobre las dos
    líneas (como `trim`).
  Test: `tests/test_sketch_fillet.py`, `tests/test_ui_sketcher_bar.py`.

- **S3 — Vista 3D: selección de planos de croquis (cuadrantes XY/XZ/YZ)**: en la clase
  pura `Viewport` (sin Qt, testeable headless):
  - `set_plane_markers(True/False)` y `plane_markers()` → lista `[{"name": "XY"|"XZ"|"YZ",
    "corners": [(px, py) × 4], "label": (px, py)}]` con el cuadrado de 20 mm centrado en
    el origen de cada plano proyectado a píxeles;
  - `pick_plane(x, y)` → nombre del plano cuyo cuadrante contiene el píxel (si se
    solapan, el del centro más cercano a la cámara) o `None`.
  Test: `tests/test_ui_plane_pick.py` (los tres `pick_plane` sobre el centroide de cada
  cuadrante devuelven su nombre; un píxel lejos devuelve `None`).

- **S4 — Cubo de vistas** en el viewport: `view_cube_faces()` → las caras visibles
  (subconjunto de las 6, sólo las que miran a la cámara)
  (`"superior", "inferior", "frontal", "posterior", "derecha", "izquierda"`) con su
  polígono en píxeles arriba a la derecha; `pick_view_cube(x, y)` → nombre de la cara;
  `set_view(name)` reorienta la cámara ortográfica (p. ej. `"superior"`: la posición
  pasa a estar en +Z del punto focal y `up` a +Y; `"frontal"`: posición en −Y, `up` +Z)
  y devuelve el nombre. Criterio: el centroide de la cara `"superior"` cumple
  `pick_view_cube` → `"superior"` y `set_view("superior")` deja el vector cámara→foco
  paralelo a (0, 0, −1) (±1e-6).
  Test: `tests/test_ui_view_cube.py`.

- **S5 — Integración en la ventana (`hk3d/ui/app.py`)**: `action_new_sketch_plane`
  («Elegir plano de croquis») activa `self.plane_pick_mode = True` y
  `viewport.set_plane_markers(True)`; el siguiente clic izquierdo en el viewport pasa
  por `plane_pick(x, y)`: si cae en un cuadrante, llama a `new_sketch(plano)` (XY/XZ/YZ),
  apaga los marcadores y sale del modo; si no cae en ninguno, no crea nada y sigue en
  modo. Un clic en el cubo de vistas llama a `viewport.set_view(nombre)` y no crea
  croquis. Los clics fuera del modo de selección conservan el comportamiento de picking
  actual (faces/edges/vertex).
  Test: `tests/test_ui_plane_pick.py`, `tests/test_ui_app.py` (sin romper los actuales).

- **S6 — Arcos en el contorno cerrado (M13b)**: `hk3d/sketch/entities.py::arc_points(center,
  start, end, samples=12)` muestrea un arco **CCW** de `start` a `end` alrededor del centro
  (inicio == fin → círculo completo, `samples + 1` puntos). `closed_loops`
  (`hk3d/sketch/feature.py`) incluye las entidades `Arc` con 48 tramos por arco, así que un
  croquis redondeado cierra como perfil:
  - cuadrado 20×20 con un redondeo r=5 en la esquina inferior izquierda → área del contorno
    400 − (25 − π·25/4) = 394.634954 mm² (±0.05); extrusión de 10 mm → volumen
    3946.34954 mm³ (±0.2 %);
  - el cuadrado sin redondeo conserva su área 400.0 mm² (±0.01);
  - `SketchPanel.add_fillet` orienta el `Arc` para que el barrido CCW sea el corto
    (π − θ = 90° en una esquina recta) y el lienzo pinta el arco como curva (no como las
    dos rectas inicio→centro→fin).
  Test: `tests/test_sketch_arcs_profile.py`.

- **S7 — Borrar entidades del croquis, visible**: `SketchPanel.delete_button` (botón con
  icono de papelera en el grupo Modificar, tooltip «Borrar seleccionado») llama a
  `delete_selection()`; el lienzo tiene `setFocusPolicy(StrongFocus)` y su
  `keyPressEvent` borra con `Supr` o `Backspace`; `MainWindow.action_delete_selected`
  lleva el atajo `Supr` y usa `_delete_selected_in_sketch()`. Borrar sin selección no
  falla (devuelve None) y otra tecla no borra nada. `tool_groups["modificar"]` sigue
  siendo la partición exacta de `TOOLS` (el botón Borrar es una acción, no una
  herramienta).
  Test: `tests/test_ui_sketcher_delete.py` (6).

- **S8 — La vista 3D acompaña al croquis (M13c)**: `_fit_parallel_scale` usa la caja
  por defecto de ±50 mm cuando el documento está vacío (antes `parallel_scale` quedaba en
  1.1e-6 y los cuadrantes se iban a ±2·10⁹ px); `Viewport.set_plane_view(plane)` orienta
  la cámara normal al plano del croquis con el eje X del croquis en horizontal;
  `new_sketch` y `new_sketch_on_face` orientan la cámara en lugar de ocultar la vista 3D
  («Croquis grande» sigue siendo un modo explícito); la acción «Elegir plano de croquis
  (vista 3D)» también está en el menú Croquis. La barra de iconos pasa a dos filas y los
  controles a dos filas, así el panel baja de 1005 px a 524 px de ancho mínimo y el
  viewport deja de quedar aplastado a 160 px (queda en 342 px con la ventana en 1200).
  Los cuadrantes crecen a 50 mm y la etiqueta de cada plano va en su sector exterior.
  Test: `tests/test_ui_sketch_3d_view.py` (8) y contrato actualizado en
  `tests/test_ui_start_planes.py`.

- **S9 — Cubo de vistas rotulado con tríada de ejes (M14)**: `Viewport.CUBE_LABELS`
  (SUPERIOR / INFERIOR / FRONTAL / POSTERIOR / DERECHA / IZQUIERDA) y
  `CUBE_SHORT_LABELS` (SUP / INF / FRONT / POST / DER / IZQ) por si el nombre no entra en
  la cara; `view_cube_faces()` devuelve `label` y `short`; `axis_triad()` da los ejes X
  (rojo `#d64545`), Y (verde `#2f9e44`) y Z (azul `#1c7ed6`) proyectados según la cámara,
  dibujados fuera del cubo (abajo a la izquierda). El cubo mide 92 px; el pintor usa el
  rótulo corto cuando el largo excede el 82 % del ancho de la cara.
  Test: `tests/test_ui_view_cube_alignment.py`.

- **S10 — Alineación animada al elegir vista o plano (M14)**: `Viewport.camera_state()`,
  `apply_camera()`, `camera_target_view(name)`, `camera_target_plane(plane)` y
  `blend_camera(a, b, t)` (foco lineal, dirección normalizada sobre la esfera, distancia
  y escala geométricas, `up` ortogonalizado). El widget expone `animate_to`,
  `animate_from`, `animate_to_view`, `animate_to_plane`, `is_animating()`,
  `finish_animation()` (QTimer 16 ms, smoothstep, 220 ms por defecto) y `click_at(x, y)`
  que resuelve cubo → plano → geometría devolviendo `"vista:<n>"`, `"plano:<n>"` o la Ref.
  Un clic en una cara del cubo anima hasta esa vista; un clic en un cuadrante de plano
  crea el croquis y **anima** la cámara desde la vista actual hasta quedar normal a la
  cara de trabajo (`MainWindow._on_plane_picked`). Criterios: `blend_camera` en t=0 y t=1
  reproduce los extremos y en t=0.5 la dirección y el `up` unitario quedan a medio
  camino; tras `finish_animation()` la dirección cámara→foco es la normal del plano
  (±1e-6).
  Test: `tests/test_ui_view_cube_alignment.py` (10).

- **S11 — Esquinas del cubo → vista isométrica, botón casa y presentación (M15)**:
  `Viewport.view_cube_corners()` devuelve las esquinas del cubo sobre caras visibles
  (7 en isométrica) con hotspot cuadrado de 11 px, `center` y `view` = dirección unitaria
  de la esquina; `home_rect()` da el botón «casa» fuera del cubo; `pick_view_cube_target(x,
  y)` resuelve **casa → esquina → cara** y devuelve `{"kind", "name", "view"}`;
  `set_view_direction(direction)` / `camera_target_direction(direction)` orientan la cámara
  a lo largo de una dirección (isométrica desde una esquina, `up` = +Z salvo dirección casi
  vertical) y `set_view("isometrica")` equivale a (1, 1, 1). Un clic en una esquina del
  cubo lleva la cámara a la vista isométrica desde esa esquina (con `up` +Z, los tres ejes
  a la vista) y anima la transición; el botón «casa» vuelve a la isométrica (1, 1, 1).
  Presentación: cubo de 104 px, sombreado distinto por orientación de cara
  (superior/frontal/derecha más claras/oscuras), hotspots de esquina azules con resaltado
  al pasar el mouse (`hover_at`, `mouseMoveEvent`) y botón «casa» con glifo de techo.
  Tests: `tests/test_ui_view_cube_alignment.py` (14).

- **S12 — Órbita, paneo y zoom con el mouse; doble clic en plano alinea sin croquizar
  (M16)**: en `Viewport`, `orbit_by(dx_px, dy_px)` (yaw alrededor de Z del mundo, pitch
  alrededor del eje derecho, distancia al foco constante, pitch limitado a
  ±(90° − 2°) para no invertir), `zoom_by(factor)` (escala acotada a [1e-3, 1e6]) y
  `pan_by(dx_px, dy_px)` (mueve foco y cámara juntos). En el widget:
  `drag_start/drag_move/drag_end` (umbral 3 px; con Shift panea, sin Shift orbita),
  `wheel_at(x, y, delta)` = `1.12 ** (-delta/120)`, y el clic se dispara **al soltar**
  si no hubo arrastre. Doble clic en un cuadrante → `double_click_at` alinea la vista a
  ese plano (animado) y emite `planeAligned` **sin crear croquis**; para no disparar la
  creación con el primer clic, el clic en plano se difiere `plane_click_delay_ms` (260 ms)
  y se confirma con `flush_plane_click()` (o se cancela con el doble clic).
  Criterios: orbitar cambia la dirección y conserva la distancia y el `up` unitario; un
  `dy` enorme no invierte la cámara; el zoom escala sin mover la cámara; el paneo mueve
  foco y cámara por igual; arrastrar 80 px orbita y mover 1 px no; doble clic en XZ con
  el modo elegir plano activo no agrega features y deja la cámara normal a XZ.
  Test: `tests/test_ui_viewport_mouse.py` (11).

## Tasks

- T1 (S2) `hk3d/sketch/fillet.py` + tests de geometría — hecho (6 tests).
- T2 (S1, S2) barra de iconos en `SketchPanel`, `TOOL_GROUPS`, `fillet` en `TOOLS`,
  `add_fillet`, iconos QPainter — hecho (8 tests en `test_ui_sketcher_bar.py`).
- T3 (S3, S4) `Viewport`: marcadores de plano, `pick_plane`, cubo de vistas, `set_view`,
  pintado de overlays en el widget Qt — hecho (9 tests en `test_ui_plane_pick.py` y
  `test_ui_view_cube.py`).
- T4 (S5) integración en `MainWindow` + tests, suite completa — hecho (4 tests en
  `test_ui_app_planes.py`).
- T10 (S12) órbita/paneo/zoom con el mouse + doble clic en plano alinea sin crear —
  hecho (11 tests). Suite: 598 tests OK.
- T9 (S11) esquinas del cubo → isométrica, botón casa, sombreado y hotspots — hecho
  (4 tests nuevos). Suite: 587 tests OK.
- T8 (S9-S10) cubo rotulado + tríada de ejes + alineación animada al clic en vista o
  plano — hecho (10 tests). Suite: 583 tests OK.
- T7 (S8) cámara sana en documento vacío, vista 3D visible y orientada al plano, barra
  compacta y cuadrantes de 50 mm — hecho (8 tests). Suite: 573 tests OK.
- T6 (S7) botón Borrar + teclas Supr/Backspace + atajo en el menú — hecho (6 tests en
  `test_ui_sketcher_delete.py`). Suite: 565 tests OK.
- T5 (S6) `arc_points`, `Arc` en `closed_loops`, orientación CCW del redondeo, pintado
  curvo del arco — hecho (5 tests en `test_sketch_arcs_profile.py`; diferencial de
  `closed_loops` con polígono/círculo/spline cerrada sin cambios).

## Log

- L1 (2026-12-28, usuario): «no hay menu para generar las diferentes tipos de lineas,
  redondeado etc [Image #1] , mira un ejemplo de fusion [Image #3], analiza los iconos,
  el menú amigable al usuario, también incluye la vista 3D y la selección de cuadrantes
  para hacer el croquis [Image #2]».
- L3 (2026-12-28, evidencia): con la cámara isométrica los tres cuadrantes se tocan en el
  origen proyectado; `pick_plane` resuelve por **intersección rayo-plano** (gana el más
  cercano a la cámara) y `pick_view_cube` recorre las caras visibles ordenadas por
  profundidad. `Viewport.reset_camera()` sobre documento vacío deja `parallel_scale`
  casi nulo (1.1e-6) → los tests fijan la cámara con `set_camera`.
- L4 (2026-12-28, pendiente original, resuelto en M13b/S6): `closed_loops` no incluía las
  entidades `Arc`; ahora sí (48 tramos por arco → área dentro de 1e-3 mm² del sector).
- L6 (2026-12-28, evidencia M13b): un arco de 12 tramos subestima el área del cuarto de
  círculo en 0.056 mm² (error de cuerda); con 48 tramos queda en ~1e-3 mm². La
  orientación del `Arc` del redondeo es CCW de `start` a `end`: si el producto cruz da
  negativo, `add_fillet` invierte start/end para barrer el ángulo corto (π − θ).
- L2 (2026-12-28, referencia visual de L1): Fusion 360 — pestaña CREAR con Línea,
  Rectángulo, Círculo, Arco, Polígono, Ranura, Spline, Elipse; MODIFICAR con Recortar,
  Desfase, Espejo, Redondeo; RESTRICCIONES; vista 3D con planos de origen XY/XZ/YZ
  etiquetados («Seleccionar un plano o una cara plana») y cubo de vistas con caras
  SUPERIOR/FRONTAL/DERECHA.
- L5 (2026-12-28, commits de M13): rama `feat/m13-ui-croquis` apilada sobre
  `feat/m12-superficies-nurbs`, 4 commits: `b446d12` fillet_corner (S2),
  `dfbbbe4` barra de iconos + herramienta Redondeo (S1-S2), `1a2c297` planos
  seleccionables + cubo de vistas (S3-S4), `eda4258` modo elegir plano en
  MainWindow + este doc (S5). Suite completa: 554 tests OK. Publicar (push / PR /
  merge) queda como decisión del usuario.
