# HK3D M12 — Superficies, espesor y NURBS con puntos de control

Cierra la brecha de modelado declarada pendiente en M10 (S9/S10) y en la deuda de
M11b: superficies con espesor, boolean de superficies y NURBS con puntos de control.
Después de M12 el foco vuelve al croquis.

## Specs

- **S1 — Superficies por loft y sweep abiertos**: `hk3d/features/surfaces.py` registra
  los tipos `surface_loft` (2+ secciones, parámetro anidado `{"ruled": {"value": bool}}`,
  por defecto `false`) y `surface_sweep` (perfil 2D + parámetro `path` = lista de puntos
  3D, mínimo 2). Ambos devuelven una **lámina (shell)** abierta, nunca un sólido:
  - loft reglado entre dos cuadrados 20×20 en z=0 y z=20 → `shape_kind` = `"shell"`,
    `kernel.area` = 1600.0 mm² (±0.1 %), `kernel.validate` verdadero;
  - sweep de un cuadrado 10×10 por la recta (0,0,0)→(0,0,30) → `shape_kind` = `"shell"`,
    `kernel.area` = 1200.0 mm² (±0.1 %), `kernel.validate` verdadero.
  (El "volumen" de GProp sobre una lámina abierta no es cero —integral 2/3 del prisma—,
  por eso la lámina se distingue por `hk3d/kernel/shapes.py::shape_kind`, nuevo en M12.)
  Test: `tests/test_features_surfaces.py`.

- **S2 — Espesor de superficie**: feature `thickness` sobre una lámina de entrada
  (Ref o `body`), parámetros `thickness` (> 0; 0 o negativo → `Hk3dError`) y dirección
  anidada `{"direction": {"kind": "out"|"in"}}` (por defecto `out`). Devuelve un sólido:
  - cara plana 20×20 con `thickness=2` → volumen 800.0 mm³ (±0.1 %);
  - manto lateral del prisma 20×20×20 (área 1600 mm²) con `thickness=1`: `in` →
    (20² − 18²)×20 = 1520.0 mm³, `out` → (22² − 20²)×20 = 1680.0 mm³ (ambos ±0.5 %),
    y `kernel.validate(result.shape)` es verdadero.
  Test: `tests/test_features_surfaces.py`.

- **S3 — Boolean de superficies y costura**: feature `surface_boolean` con opción anidada
  `{"operation": {"kind": "cut"|"fuse"|"common"}}` sobre dos caras/láminas, y feature
  `sew` que cose N láminas (tolerancia anidada `{"tolerance": {"value": mm}}`, por
  defecto 1e-3):
  - dos caras planas 20×20 (z=0) y 10×10 desplazada a (10,10) (solape 10×10 dentro de A):
    `common` → área 100.0 mm², `cut` (A−B) → 300.0 mm², `fuse` → 400.0 mm² (= A, ±0.1 %)
    — criterio a nivel kernel; a nivel feature, dos mantos de prisma 20×20×20 con
    desplazamiento (10,0): `common` → 400.0 mm², `cut` → 1200.0 mm² (±0.1 %);
  - `sew` de las 6 caras de un cubo de 10 mm → `shape_kind` = `"solid"`, `kernel.volume`
    = 1000.0 mm³ (±0.1 %) y `validate` verdadero; a nivel feature, coser dos mantos
    apilados (z 0..20 y 20..40) da una lámina de 3200.0 mm² (±0.1 %) sin duplicar el
    borde compartido.
  Test: `tests/test_features_surfaces.py`.

- **S4 — Curva NURBS con puntos de control en el croquis**: `hk3d/nurbs.py` expone
  `nurbs_eval(control_points, degree, t, weights=None)` y
  `nurbs_weights(control_points, weights=None)` (De Boor racional, `t` en `[0, 1]`, clamp en los extremos, `Hk3dError` si
  `degree < 1` o `len(control_points) < degree + 1`). Entidad de croquis `nurbs` con
  `control_points` (lista de ids de punto), `degree`, `weights` opcionales y `closed`:
  - Bézier cúbica con control [(0,0),(0,10),(10,10),(10,0)]: t=0.5 →
    x = 5.0, y = 7.5 (±1e-9); t=0 → primer punto de control y t=1 → último (±1e-9);
  - grado 1 → polilínea exacta en el punto medio (±1e-9);
  - pesos [1,2,1] con grado 2 y control [(0,0),(5,10),(10,0)]: t=0.5 → 
    ( (0.25·0 + 0.5·2·5 + 0.25·10) / (0.25·1 + 0.5·2 + 0.25·1), same y ) =
    (5.0, 5.0) (±1e-9);
  - un croquis cerrado con una `nurbs` cerrada produce un contorno (24 muestras) con
    área finita (`kernel.make_face` válida, área > 50 mm²) y `recompute` no falla; con
    `closed` la curva vuelve al primer punto de control; la entidad sobrevive
    `Sketch.to_dict`/`from_dict` conservando `control_points`, `degree`, `weights`.
  Test: `tests/test_nurbs_math.py`, `tests/test_sketch_nurbs.py`.

- **S5 — Superficie NURBS**: feature `nurbs_surface` con parámetros `control_points`
  (grilla m×n de `[x,y,z]`), `degree_u`, `degree_v` y `weights` opcional (m×n);
  `hk3d/nurbs.py::nurbs_surface_eval(grid, degree_u, degree_v, u, v, weights=None)` y
  `nurbs_surface_area` (integración de Gauss 8×8). Devuelve una cara OCCT:
  - grilla 2×2 con grado (1,1), cuatro esquinas (0,0,0),(10,0,0),(0,10,0),(10,10,0) →
    área 100.0 mm² (±0.1 %) y `validate` verdadero;
  - grilla 3×3 con grado (2,2) en z = x·y/10: la evaluación en 5 pares (u,v) coincide
    con el oráculo Bernstein (±1e-6) y el área está dentro de ±2 % de la integral del
    oráculo;
  - mover un punto de control interior cambia el área (> 1 %).
  Test: `tests/test_features_surfaces.py`.

- **S6 — Serialización, hash y STEP**: un documento con `surface_loft` → `thickness` → STEP
  sobrevive `Document.to_dict`/`from_dict` sin perder features, `geometry_hash` es estable
  y cambia al cambiar el espesor, y el STEP exportado/reimportado conserva el volumen
  dentro de ±0.1 %.
  Test: `tests/test_m12_e2e.py`.

## Tasks

- T1 (S1) `surface_loft` + `surface_sweep` — hecho (kernel `surface_sweep`, `shape_kind` en shapes.py; features en `hk3d/features/surfaces.py`).
- T2 (S2) `thickness` — hecho (kernel `thicken` con `BRepOffset_MakeOffset` + join Intersection).
- T3 (S3) `surface_boolean` + `sew` — hecho (kernel `sew` con `BRepBuilderAPI_Sewing` → sólido si cierra).
- T4 (S4) `hk3d/nurbs.py` + entidad `nurbs` de croquis — hecho (De Boor racional, clamp, contorno con 24 muestras).
- T5 (S5) `nurbs_surface` — hecho (kernel `nurbs_surface` con `Geom_BSplineSurface` + `Array2_gp_Pnt`).
- T6 (S6) serialización/hash/STEP + suite completa — hecho.

Tests: `tests/test_features_surfaces.py` (15), `tests/test_nurbs_math.py` (8),
`tests/test_sketch_nurbs.py` (2), `tests/test_m12_e2e.py` (3).

## Log

- L1 (2026-12-28, usuario): «ok termina con superficies/ NURBS porque luego quiero
  dedicarme a mejorar el tema de croquis».
- L2 (2026-12-28, pendiente declarado en hk3d-m10-croquis-pro.md y en el estado
  guardado que el usuario avala con L1): «superficies con espesor, boolean de
  superficies, NURBS con puntos de control».
- L3 (2026-12-28, evidencia): `BRepOffsetAPI_MakeThickSolid` sobre una lámina abierta
  NO da sólido (devuelve otra lámina); el espesor correcto sale de
  `BRepOffset_MakeOffset(...).MakeThickSolid()` con join `GeomAbs_Intersection`
  (con `GeomAbs_Arc` las esquinas se redondean: manto out 1662.83 en vez de 1680.0).
- L4 (2026-12-28, evidencia): en este OCP las arrays de OCCT son
  `OCP.collections.{Array2_gp_Pnt, Array2_double, Array1_double, Array1_int}`
  (`OCP.TColgp`/`OCP.TColStd` están vacíos); `Geom_BSplineSurface(poles, weights,
  uknots, vknots, umults, vmults, du, dv, False, False)` + `BRepBuilderAPI_MakeFace(surf, tol)`.
- L5 (2026-12-28, evidencia): el "volumen" de GProp sobre una lámina abierta no es cero
  (da 2/3 del prisma que la encierra), así que la distinción lámina/sólido va por
  `hk3d/kernel/shapes.py::shape_kind` (`"shell"` vs `"solid"`).
- L6 (2026-12-28, commits de M12): rama `feat/m12-superficies-nurbs` desde `main`
  (6a422cf), 5 commits como límites de slice (1727 líneas autoradas):
  `8f169cd` nurbs math (347), `d2af2de` kernel surface ops (232),
  `c01dd9f` sketch nurbs entity (176), `c99555f` features/surfaces (371),
  `c0af935` tests + feature doc (599). Cada slice pasa la suite completa;
  publicar (push / PR / merge) queda como decisión del usuario.
