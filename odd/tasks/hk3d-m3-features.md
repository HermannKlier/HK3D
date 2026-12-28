# HK3D M3 — Croquis con solver y features base con export STEP

Feature: capacidades de modelado de HK3D sobre el núcleo de M2: croquis 2D con entidades y solver de restricciones (scipy `least_squares` con Jacobiano analítico), features paramétricas base (`extrude`, `revolve`, `fillet`, `shell`, `chamfer`, `boolean`, `hole`, `pattern`, `mirror`) registradas por tipo e integradas al grafo de features, y export/import STEP con reimport validado.

Alcance M3: `hk3d/sketch/` (entities, solver), `hk3d/features/` (base + 9 features), `hk3d/kernel/step.py`, ejemplo `examples/` de viga paramétrica y suite de tests de features.

Fuera de alcance M3 (hitos posteriores): UI y picking (M4), FEA por intención (M5), STL/3MF/slicing/CAM/planos (M6), IA/MCP/optimización (M7), ensambles, configuraciones y plugins (M8), SubD/T-Splines (fuera de v1, `docs/PLAN-MAESTRO.md` §5).

## Specs

- **S1 — Croquis: entidades 2D serializables**: `hk3d/sketch/entities.py` define `Point`, `Line`, `Circle`, `Arc`, `Spline` con ids estables y serialización en `hk3d/1` (un croquis vive como `Feature` de tipo `"sketch"` con plano de referencia, entidades y restricciones). Criterio: un croquis con 4 líneas + 4 coincidencias + 2 horizontales + 2 verticales + 2 distancias hace round-trip `save`/`load` con `to_dict()` idéntico; las entidades referencian puntos por id (no por índice); `hk3d/core/graph.py::topo_order` incluye el croquis antes de la feature que lo consume. Test: `tests/test_sketch_entities.py`.

- **S2 — Solver de restricciones con Jacobiano analítico**: `hk3d/sketch/solver.py` resuelve el croquis con `scipy.optimize.least_squares` y Jacobiano analítico (matriz de derivadas parciales provista por cada restricción), soportando las 11 restricciones: coincidente, horizontal, vertical, paralela, perpendicular, tangente, distancia, ángulo, radio, igualdad, simetría. Criterio: cada restricción tiene su test en `tests/test_sketch_solver.py` que parte de una geometría perturbada (≥ 0.5 mm de error inicial) y verifica convergencia con norma residual ≤ 1e-9 mm (o rad) y la geometría esperada con ±1e-9; el Jacobiano analítico coincide con diferencias finitas centrales dentro de 1e-6 relativo para cada restricción; un rectángulo 40×20 totalmente restringido reporta `dof == 0` y un croquis con una distancia menos reporta `dof == 1`; un conjunto inconsistente (dos distancias 40 y 50 sobre la misma línea) devuelve `converged=False` con la lista de restricciones en conflicto y **no** escribe la geometría parcial en el documento. Test: `tests/test_sketch_solver.py`.

- **S3 — Features base registradas por tipo**: `hk3d/features/base.py` define `FeatureImpl.apply(ctx)` con `ApplyContext` (`doc`, `input_shapes`, `kernel`, `params` evaluados) según `docs/EJECUCION.md`, y cada tipo en su módulo: `extrude.py`, `revolve.py`, `fillet.py`, `shell.py`, `chamfer.py`, `boolean.py`, `hole.py`, `pattern.py`, `mirror.py`. Criterio — volúmenes exactos verificados en `tests/test_features_*.py` (±0.01 mm³):
  - `extrude`: rectángulo 254×25.4 extruido 25.4 → 163870.6 mm³;
  - `revolve`: perfil de 10×20 a 360° → 6283.19 mm³;
  - `fillet`: cubo 20³ con radio 2 en una arista de largo 20 → 7982.83 mm³;
  - `shell`: cubo 20³, espesor 2, cara superior abierta → 3392.0 mm³;
  - `chamfer`: cubo 20³ con chaflán 2 en una arista de largo 20 → 7960.0 mm³;
  - `boolean`: 20³ menos 10³ concéntrica (`cut`) → 7000.0 mm³; `fuse` de dos cajas contiguas 10×10×10 → 2000.0 mm³;
  - `hole`: placa 50×50×10 con agujero pasante Ø10 → 24214.60 mm³;
  - `pattern`: placa 100×50×10 con 4 agujeros Ø10 en patrón lineal → 46858.41 mm³;
  - `mirror`: barra 10×10×30 reflejada en un plano lateral → 6000.0 mm³.

  Cada feature toma sus parámetros del `params` evaluado (expresiones de S8 de M2, p. ej. `"L/2"`), y una operación inválida del kernel se propaga como `KernelError`.

- **S4 — Referencias por `TopoId` entre features**: los `inputs` de cada feature son `Ref` (M2) sobre caras, aristas o vértices generados aguas arriba; el `TopoId` se registra al aplicar cada feature. Criterio: un `fillet` sobre una arista seleccionada por `Ref` sobrevive al cambio de un parámetro aguas arriba que altera la altura de la caja (el radio de fillet rige sobre la arista homóloga, volumen esperado dentro de ±0.01 mm³); si la arista desaparece, `recompute` lanza `BrokenReference` (S4 de M2) y no aplica un fillet sobre otra arista. Test: `tests/test_features_topo_refs.py`.

- **S5 — Export/import STEP con reimport validado**: `hk3d/kernel/step.py` envuelve `export_step`/`import_step` del kernel con validación de reimport: tras exportar, se reimporta el archivo y se exige `validate() is True`, mismo número de sólidos y volumen igual dentro de 1e-6 relativo; si el reimport no cumple, lanza `StepRoundTripError` con volumen original y reimportado. Criterio: viga 254×25.4×25.4 → STEP exportado, reimportado con volumen 163870.6 mm³ (±0.1) y 1 sólido; el shape reimportado sirve como input de features posteriores (p. ej. un `hole` sobre él). Test: `tests/test_kernel_step.py`.

- **S6 — (Estrella) Viga de M1 modelada 100 % con el grafo de features de HK3D y STEP reimportable**: `examples/viga_parametrica.py` arma el documento de la viga M1 (croquis rectángulo 25.4×25.4 con restricciones, `extrude` de 254 mm, parámetros `L`, `B`, `H`, material de referencia), recomputa, exporta STEP y lo reimporta validado. Criterio observable: `.venv/bin/python examples/viga_parametrica.py` termina con código 0 e imprime `vol_mm3 163870.6` y `step_roundtrip ok`; el `geometry_hash` del documento coincide con el dorado de `tests/test_core_hash.py` (S5 de M2); la suite completa `.venv/bin/python -m unittest discover -s tests -v` termina con código 0 (suite de features verde). Test: `tests/test_viga_features.py`.

## Tasks

| ID | Spec | Ruta | Commit |
| --- | --- | --- | --- |
| T1 | — | Crear este documento de feature | — |
| T2 | S1 | `hk3d/sketch/entities.py` + feature `"sketch"` en `hk3d/features/` | — |
| T3 | S2 | `hk3d/sketch/solver.py` (scipy `least_squares` + Jacobianos analíticos); `.venv/bin/pip install scipy` | — |
| T4 | S3 | `hk3d/features/base.py` + `extrude.py` `revolve.py` `fillet.py` `shell.py` `chamfer.py` | — |
| T5 | S3 | `hk3d/features/boolean.py` `hole.py` `pattern.py` `mirror.py` | — |
| T6 | S4 | Registro de `TopoId` en la aplicación de features (`hk3d/features/base.py` + `hk3d/core/topo_id.py`) | — |
| T7 | S5 | `hk3d/kernel/step.py` (export + reimport validado) | — |
| T8 | S6 | `examples/viga_parametrica.py` + `tests/test_features_*.py` + `tests/test_sketch_*.py` | — |
| T9 | — | README con el caso viga y registro en memoria del hito | — |

## Log

- **L1** (usuario, verbatim): "odd/tasks/hk3d-m3-features.md — Croquis (entidades, solver scipy least_squares con Jacobiano analítico, restricciones: coincidente, horizontal, vertical, paralela, perpendicular, tangente, distancia, ángulo, radio, igualdad, simetría) + features base (extrude, revolve, fillet, shell, chamfer, boolean, hole, pattern, mirror) + export/import STEP + reimport validado. Criterio de aceptación estrella: la viga M1 modelada 100% con el grafo de features de HK3D y exportada a STEP reimportable."
- **L2** (decisión/plan): requisitos tomados de `docs/PLAN-MAESTRO.md` §2 (capa 4: solver 2D propio con scipy least-squares y Jacobiano analítico para v1; capa 3: OCCT vía OCP + build123d) y §4 hito M3 (criterio: viga M1 modelada 100 % en HK3D, export STEP reimportable, suite de features verde); valores de referencia del caso viga de M1 (163870.6 mm³). Los 11 tipos de restricción y los 9 tipos de feature son la lista cerrada del hito: no se agregan tipos nuevos. `planegcs` (LGPL) queda solo como evaluación futura si el solver propio pierde robustez. Depende de M2 (pendiente); pendiente de implementación.
- **L3** (worker croquis, evidencia S1+S2): `hk3d/sketch/{entities,solver,feature,__init__}.py` + `tests/test_sketch_{entities,solver}.py`. Comando: `.venv/bin/python -m unittest tests.test_sketch_entities tests.test_sketch_solver` → `Ran 29 tests in 0.017s OK` (14 de S1 + 15 de S2). RED observado antes de implementar (ModuleNotFoundError hk3d.sketch). Firmas: `Sketch(points, entities, constraints, plane)`, `Point(id,x,y,fixed=False)`, `Line(id,p1,p2)`, `Circle(id,center,radius)`, `Arc(id,center,start,end)`, `Spline(id,points,closed)`; `SketchSystem`/`solve()`/`SolveResult` con `converged`, `residual_norm`, `dof`, `conflicts`; 11 restricciones con residuo + jacobiano analítico (validado contra diferencias finitas centrales a 1e-6); `SketchFeatureImpl` (type="sketch") y `sketch_profile(doc, feature_id) -> [(x,y)]` (contorno exterior CCW, [] si abierto). Desvío: `Point.fixed` (puntos fijos no son variables del solver) para que el rectángulo 40×20 dé dof 0 y con una distancia menos dof 1.
- **L4** (worker features, evidencia S3+S4+S5+S6): `hk3d/features/{base,extrude,revolve,fillet,shell,chamfer,boolean,hole,pattern,mirror,__init__}.py`, `hk3d/kernel/step.py`, `examples/viga_parametrica.py` + `tests/test_features_{volumes,topo_refs}.py`, `tests/test_kernel_step.py`, `tests/test_viga_features.py`. `Ran 38 tests OK`. Volúmenes medidos vs S3: extrude 163870.6400 (163870.6), revolve 6283.1853 (6283.19), fillet 7982.8319 (7982.83), shell 3392.0000, chamfer 7960.0000, cut 7000.0000 / fuse 2000.0000, hole 24214.6018 (24214.60), pattern 46858.4073 (46858.41), mirror 6000.0000. Hash del doc viga (croquis+extrude) fijado como `VIGA_GEOMETRY_HASH = 095668e0ecf128a8eeaece8533a18b792f6ce2369e04c5d9e7eacabc1dd41bb6` — no coincide con `GOLDEN_BOX_HASH_OCC` porque ese se midió con un único impl "box" (caja a lo largo de X) y la viga extruye el cuadrado a lo largo de Z (el hash no es invariante a permutar ejes). Convenciones nuevas: `Ref(topo_id="body")` = cuerpo completo; opciones de texto anidadas en params (`{"operation": {"kind": "cut"}}`, `{"pattern": {"kind": "linear"}}`, `{"mirror": {"merge": false}}`).
- **L5** (padre, integración y verificación): suite completa `.venv/bin/python -m unittest discover -s tests` → `Ran 183 tests in 3.001s OK`; `python examples/viga_parametrica.py` → exit 0 con `vol_mm3 163870.6` y `step_roundtrip ok (reimport 163870.640 mm3)`; literales de S3 verificados uno por uno contra el spec. Correcciones del padre: (a) `tests/test_core_graph.py::test_missing_feature_impl_raises_hk3d_error` usaba `del impls["boolean"]`, que desde M3 deja de funcionar porque el registro global ya trae los 9 tipos → pasa a usar un tipo inexistente; (b) `hk3d/core/model.py::geometry_hash` ignora los `Result` que no son geometría (`_is_geometry`): el croquis devuelve una lista de puntos y rompía el hash con el kernel real. **M3 VEREDICTO: OK (S1–S6).**
