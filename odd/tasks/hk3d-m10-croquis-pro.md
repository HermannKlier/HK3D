# HK3D M10 — Croquis estilo SolidWorks/Fusion: UX pro y herramientas

Feature: llevar el croquis de HK3D a la experiencia de SolidWorks/Fusion/Inventor —
grilla, preview en vivo mientras se dibuja, selección y arrastre de puntos, borrado,
cotas al vuelo, enganches con auto-restricción y un juego amplio de herramientas de
creación — y dejar la puerta abierta a herramientas tipo Rhino (curvas NURBS, loft,
sweep) en M11.

Alcance M10: `hk3d/ui/sketcher.py` (lienzo interactivo + herramientas + selección) y
`hk3d/ui/app.py` (menú de herramientas y edición). Tests headless en
`tests/test_ui_sketcher_ux.py`.

Fuera de alcance M10 (M11): curvas interpoladas/NURBS con puntos de control, loft,
sweep, superficies y espesor, trim/extend de curvas, patrones en el croquis.

## Specs (rebanada 1 — núcleo de la UX)

- **S1 — Grilla con paso "lindo"**: el lienzo dibuja una grilla de fondo con paso
  1/2/5·10^k mm elegido según el tamaño de la vista, ejes X/Y marcados y el origen.
  Criterio: `canvas.grid_step()` devuelve un paso > 0 del conjunto {1,2,5}·10^k y la
  grilla se pinta con `QPainter` (funciona en `QT_QPA_PLATFORM=offscreen`).
- **S2 — Preview en vivo (rubber band)**: con una herramienta de dibujo activa y un
  clic pendiente, el lienzo muestra la geometría provisoria desde el punto pendiente
  hasta el cursor (`panel.set_hover(x, y)` / `panel.preview_items()`).
  Criterio: tras un clic con `line`, `preview_items()` devuelve una línea del punto
  pendiente al cursor; con `circle`, un círculo centro→cursor; con `rectangle`, el
  rectángulo provisorio; sin herramienta de dibujo o sin clic pendiente, lista vacía.
- **S3 — Seleccionar, arrastrar y borrar**: herramienta `select`: clic cerca de un
  punto lo selecciona y arrastrarlo lo mueve (`drag`); clic cerca de una entidad la
  selecciona; `delete_selected()` borra la entidad o el punto seleccionado (y las
  entidades que lo usan) y deja el croquis consistente. Criterio: arrastrar un punto
  de una línea 0→20 mm hasta 30 mm deja la línea en 30 mm tras resolver;
  `delete_selected()` sobre una entidad baja el conteo de entidades en 1 y no deja
  puntos huérfanos; el documento no cambia hasta `solve()`.
- **S4 — Cota al vuelo**: después de dibujar una línea (o un círculo), `apply_last_dimension(valor)`
  agrega la cota correspondiente (distancia o radio) con ese valor y resuelve.
  Criterio: una línea dibujada a mano con `apply_last_dimension(25.0)` queda de
  exactamente 25.0 mm (±1e-9) y la cota existe en `sketch.constraints`.

## Specs (rebanada 2 — más herramientas, próxima iteración)

- **S5 — Rectángulo por 3 puntos, polígono regular, ranura (slot), elipse**: herramientas
  nuevas con la misma mecánica de clics y preview.
- **S6 — Spline interpolada por clics** (Curva pasante) y **punto** libre.
- **S7 — Restricciones automáticas al enganchar**: coincidencia, horizontal/vertical,
  perpendicular/tangente inferidas por el enganche al pasar cerca de otra entidad.
- **S8 — Trim / offset / espejo / patrón** en el croquis.

## Specs (M11 — tipo Rhino)

- **S9 — Curvas NURBS**: spline con puntos de control, inserción/borrado, grado.
- **S10 — Superficies**: loft, sweep, red de curvas, espesor y boolean de superficies.

## Tasks

| ID | Spec | Ruta | Commit |
| --- | --- | --- | --- |
| T1 | — | Crear este documento de feature | — |
| T2 | S1 | `hk3d/ui/sketcher.py`: grilla + ejes + origen | — |
| T3 | S2 | `hk3d/ui/sketcher.py`: hover + `preview_items()` + pintado con preview | — |
| T4 | S3 | `hk3d/ui/sketcher.py`: herramienta `select`, `move_point`, `delete_selected` | — |
| T5 | S4 | `hk3d/ui/sketcher.py`: `apply_last_dimension(valor)` | — |
| T6 | S1-S4 | `tests/test_ui_sketcher_ux.py` | — |
| T7 | S5-S10 | (rebanadas siguientes) | — |

## Log

- **L1** (usuario, verbatim): "quisiera que la forma de crear un croquis sea muy similar a un solidwork, fusion, inventor, algo simple con muchas herramientas para crear y por ahí aumentar las herramientas de un rhinocero por ejemplo"
- **L2** (decisión/plan): se ataca primero la UX del croquis (como SolidWorks/Fusion) en
  rebanadas: slice 1 = grilla, preview, selección/arrastre/borrado, cota al vuelo; slice 2 =
  más herramientas de creación (rectángulo 3 puntos, polígono, ranura, elipse, spline, punto),
  restricciones automáticas por enganche y edición (trim/offset/espejo/patrón); M11 = Rhino
  (NURBS, loft, sweep, superficies).
- **L3** (padre, rebanada 1 — S1…S4): `hk3d/ui/sketcher.py` — grilla `grid_step()` (1/2/5×10^k)
  pintada con `QPainter`; preview en vivo (`set_hover`, `preview_items`) para rectángulo/línea/
  polilínea/círculo/arco; herramienta `select` (primera de `TOOLS`) con `select_point`,
  `select_entity`, `selected()`, `move_point`, `end_drag`, `delete_selected` y `_drop_orphans`;
  `undo_last` reusa `_drop_orphans`; `apply_last_dimension(valor)` (cota de distancia o radio al
  último trazo + solve); arranstre con botón izquierdo en el lienzo (press/move/release) y
  hover con `setMouseTracking(True)`; punto seleccionado resaltado en el dibujo.
  `hk3d/ui/app.py`: menú **Croquis → Herramienta de dibujo** suma *Seleccionar* y *Borrar
  seleccionado*.
- **L4** (padre, evidencia): `tests/test_ui_sketcher_ux.py` → `Ran 17 tests OK` (grilla, preview
  de las 4 herramientas, arrastre de punto 20→30 mm, doc sin comitear hasta `end_drag`, borrar
  entidad y punto, `_nearest_entity`/`_nearest_point`, cota al vuelo: línea dibujada a 13 mm
  queda en 25.0 mm ±1e-9 y círculo r=7 queda r=12.0 ±1e-9). Suite completa: `discover -s tests`
  → `Ran 453 tests OK`. **M10 rebanada 1 VEREDICTO: OK (S1–S4).**
- **L5** (padre, rebanada 2 — S5, S7, S8 parciales): `hk3d/ui/sketcher.py` suma herramientas
  `point`, `polygon` (n lados, spin "Lados" 3..64, 2 clics: centro y vértice), `slot` (ranura por
  dos centros y radio, armada con rectas + semicírculos muestreados para que el contorno se
  extruya), `rect3` (rectángulo girado por 3 puntos), `trim` (recorte de líneas en sus
  intersecciones: `_interseccion_parametro` + `trim_at`), `offset` (desfase de líneas y círculos
  con `distance_spin`) y `mirror` (espejo respecto de X o Y). Inferencia estilo SW: `draw_line`
  agrega `horizontal`/`vertical` automáticamente si el trazo es casi alineado (tolerancia 5 px
  vía `_tolerancia_inferencia`). Menú `Croquis → Herramienta de dibujo` actualizado con todas.
  Tests: `tests/test_ui_sketcher_tools.py` → `Ran 12 tests OK` (punto, hexágono 3√3/2·R²·5=1299.04 mm³,
  triángulo, rect3 20×10×5=1000 mm³, ranura ≈ (π·5²+2·5·20)·4 dentro del 5 %, inferencia H/V y
  diagonal sin cota, desfase a y=+5, espejo a y=-10, trim de la mitad izquierda → queda una línea
  de x=10 a x=20, trim sin cruce borra la línea). Suite completa: `discover -s tests` →
  `Ran 465 tests OK`. **M10 rebanada 2 VEREDICTO: OK (S5, S7, S8: polygon/slot/rect3/trim/offset/
  mirror + inferencia H/V).** Sigue pendiente: spline por clics y elipso (S6), cota al vuelo
  desde la UI (hoy por API), extrusión de contornos con huecos.
- **L6** (padre, rebanada 3 — S6 + huecos + cota en la UI): `hk3d/sketch/feature.py`
  (`closed_loops` devuelve TODOS los contornos deduplicados, con los círculos como contornos y
  las `Spline` cerradas muestreadas con Catmull-Rom `_muestrear_spline_cerrada`;
  `closed_outer_contour` queda como wrapper; `poligono_contiene`; `sketch_loops`; `meta["loops"]` y
  si hay huecos el `Result.shape` es una **cara con huecos**), `hk3d/kernel/occ.py::make_face(loops)`
  (huecos con orientación CW: si no, BRepCheck falla), `hk3d/ui/sketcher.py` (herramientas `spline`
  — puntos + doble clic termina y cierra — y `ellipse` — 3 clics: centro, semieje mayor, semieje
  menor → Spline cerrada de 8 puntos —; campo `Cota` + botón *Aplicar cota* → `apply_last_dimension`),
  menú Croquis → Herramienta de dibujo con Spline y Elipse.
  `tests/test_ui_sketcher_curves.py` → `Ran 7 tests OK`: spline cerrada de 4 puntos → perfil ≥ 24
  vértices → extruye; elipse 20×10 extruida 5 mm = π·20·10·5 (±5 %); cuadrado 40×40 con círculo
  r=10 → 2 contornos → extrusión con hueco 12863.5 mm³ vs (1600−π·100)·10 = 12858.4 (±1 %);
  cota desde el campo de la UI → línea de 25.0 mm ±1e-9; texto inválido no hace nada. Suite
  completa: `Ran 472 tests OK`. **M10 rebanada 3 VEREDICTO: OK (S6, huecos, cota UI).**

- **L7** (padre, cierre M10 + arranque M11): `hk3d/ui/start.py` — pantalla de inicio estilo
  Fusion ("¿Qué deseás crear?") con tarjetas (`part` → documento nuevo, `example` → viga 254 mm,
  `assembly` y `drawing` deshabilitadas "próximamente") + texto de unidades; `app.main` la muestra
  si no se pasó documento (no en offscreen) y `Documento → Nuevo… (elegir tipo)` la reabre; el
  launcher `HK3D.app` ya no fuerza el ejemplo (arranca en la pantalla de inicio).
  Croquis grande: `MainWindow.set_sketch_focus(on)` oculta árbol/timeline/viewport/inspector y
  agranda el lienzo (mínimo 520 px); `Croquis → Croquis grande` alterna y `new_sketch` lo activa.
  Cota con el mouse: herramienta `dimension` (`dimension_click`): clic en una línea/círculo o en
  dos puntos usa el valor del **campo Cota** (o la medida actual si está vacío), agrega la
  restricción y **resuelve** (el croquis se acomoda); `measure(entity_id)` informa largo/radio.
  Arranque M11 (planos): `Sketch.plane` se respeta en `SketchFeatureImpl.apply` (cara en su plano
  con `kernel.place(origin, normal, x_axis)`; `extrude` usa la normal de la cara cuando no se le
  pasa dirección); `Documento → Nuevo croquis en plano XZ / YZ` y **`Nuevo croquis en la cara
  elegida`** (toma la Ref pickeada en el viewport → plano con origen en el centro de la cara y su
  normal). Hallazgos: en este OCP el casteo es `TopoDS.Face(shape)` (no `Face_s`); `shapes.as_face`
  hace robusta la lectura de caras. Tests `tests/test_ui_start_planes.py` (15): tarjetas, croquis
  grande, plano XZ → extrusión 1000 mm³ por la normal, cota por mouse (línea 13 → 30 mm, círculo
  r 7 → 12, campo vacío conserva 13), croquis en cara (origen z=0, normal ±Z). Suite:
  `Ran 487 tests OK`. **M11 rebanada 1 (planos + croquis en cara) VEREDICTO: OK**; sigue loft /
  sweep / superficies.

- **L8** (padre, cierre de pendientes — M11b + fix + git): **loft y sweep**:
  `hk3d/kernel/occ.py::loft(sections)` (BRepOffsetAPI_ThruSections, secciones = lista de
  puntos o caras vía `_alambre_de`) y `sweep(profile, path_points)` (BRepOffsetAPI_MakePipe);
  features `hk3d/features/loft.py` (`LoftImpl`, inputs = 2+ croquis en orden de `ctx.refs` — no
  usa `geometry_inputs` porque descarta los perfiles-lista) y `sweep.py` (`SweepImpl`, params
  `path` = [[x,y,z],...]); registradas en `features/__init__.py` y agregadas a `feature_dsl.TIPOS`.
  **Fix de `revolve_profile`**: el perfil (r,z) se ubica en el plano que CONTIENE el eje
  (`_perpendicular_a(direction)`), así `axis_origin` puede estar en cualquier punto 3D (antes:
  eje fuera del plano del perfil → toroide). `shapes.as_face` tolera `TopoDS_Shape` genérico.
  Tests `tests/test_features_loft_sweep.py` (5): loft 20×20 → 10×10 a 20 mm de altura = 4666.7 mm³
  (h/3·(A1+A2+√(A1·A2))), sweep cuadrado 10×10 por 20 mm = 2000 mm³, revolve con eje en (20,20)
  = π·25·20 y centroide (20,20). Suite: `Ran 492 tests OK`.
  **Git**: `git init -b main` en HK3D con `.gitignore` (.venv, __pycache__, estudios, logs,
  backups) y 15 commits por unidad de trabajo (core, kernel, sketch, features, fea, io, cam+dibujo,
  ui, ai, assembly, tests, docs, examples, launcher). 147 archivos versionados.
  **M11b (loft, sweep, revolve con eje arbitrario) VEREDICTO: OK.** Pendiente: superficies con
  espesor, boolean de superficies, NURBS con puntos de control editables, evidencia del LLM real
  de M7.
