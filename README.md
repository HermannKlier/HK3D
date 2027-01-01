# HK3D

**App propia de modelado 3D paramétrico, mallado, FEA, CAM e impresión 3D**, con
núcleo propio sobre **OCCT** y motores libres invocados por subproceso.

Repo: <https://github.com/HermannKlier/HK3D>

| Función | Motor |
|---|---|
| Kernel B-rep, features, TopoId (naming persistente) | **OCCT 8.0 vía OCP**, en proceso (código propio) |
| Croquis 2D con restricciones | solver propio (scipy `least_squares`, Jacobiano analítico, 11 restricciones) |
| Superficies y NURBS | OCCT (`BRepOffset` para espesor, `Geom_BSplineSurface`) + matemática propia en `hk3d/nurbs.py` |
| UI de croquis y vista 3D | PySide6 + PyVista: barra de iconos, redondeo, cubo de vistas, planos XY/XZ/YZ seleccionables, órbita/zoom |
| Mallado | Gmsh 5.0 por **subproceso CLI** (tetraedros C3D10) |
| Solver FEA | CalculiX `ccx` 2.23 por subproceso (verificación vs. Navier ±20 %) |
| Post-proceso | parser `.frd` propio + numpy |
| Impresión 3D | OrcaSlicer 2.5 CLI → G-code + chequeo de imprimibilidad (overhang/pared/puentes) |
| CAM | FreeCAD Path por subproceso |
| Planos | HLR de OCCT → SVG / PDF |
| IA | servidor MCP propio (stdio), DSL de features (nunca malla), reparación y optimización con FEA |

## Arranque rápido

**App de escritorio**: doble clic en `HK3D.app` (macOS) → pantalla de inicio *"¿Qué deseás crear?"*.
Alternativa por consola:

```sh
cd HK3D
source .venv/bin/activate
python -m hk3d.ui.app                      # ventana (pantalla de inicio)
python -m hk3d.ui.app ejemplos/viga_m3.hk3d   # abre un documento
```

**Ejemplos y tests**:

```sh
python examples/viga_m1.py            # M1: FreeCAD → Gmsh → CalculiX → post
python examples/viga_parametrica.py   # M3: croquis + extrude + STEP reimportado
python examples/viga_m6.py            # M6: STL → imprimibilidad → G-code (OrcaSlicer)
python examples/viga_m7.py "viga de 300 mm que aguante 2 kN"   # M7: NL → features → FEA
python examples/ensamble_m8.py        # M8: placa + pasador, joint y variante por tabla
python -m unittest discover -s tests  # 602 tests
```

**Motores externos**: `gmsh` (Homebrew), `ccx`/`freecadcmd` (bundle de FreeCAD),
`OrcaSlicer` (app). Rutas configurables con `HK3D_FREECAD_BIN`, `HK3D_GMSH_BIN`,
`HK3D_ORCASLICER_BIN`. Guía de uso de la interfaz: `docs/GUIA-RAPIDA.md`.

Rutas a los motores se sobreescriben con `HK3D_FREECAD_BIN` (bundle FreeCAD)
y `HK3D_WORKDIR` (directorio de estudios; por defecto `HK3D/estudios/`).

## M3 — croquis, features y STEP

`hk3d/sketch/` (entidades + solver con 11 restricciones y Jacobiano analítico) ·
`hk3d/features/` (extrude, revolve, fillet, shell, chamfer, boolean, hole,
pattern, mirror) · `hk3d/kernel/step.py` (STEP con reimport validado).

```
sketch (rectángulo 25.4×25.4, dof 0) → extrude 254 → 163870.6 mm³ → STEP → reimport ok
```

## Estructura

```
hk3d/
  core/          model, graph, topo_id, history, units, parameters, serialize, errors, config
  kernel/        backend (Protocol), occ (OCP), shapes, step
  nurbs.py       curvas y superficies NURBS (De Boor racional, área por Gauss)
  sketch/        entities (Line/Circle/Arc/Spline/Nurbs), solver, feature, fillet
  features/      base + 9 tipos base, loft, sweep y surfaces (surface_loft, surface_sweep,
                 thickness, surface_boolean, sew, nurbs_surface)
  fea/           mesher, results, solver, verify, intent, study
  io/            stl, threemf, buildability
  cam/           orca (OrcaSlicer CLI), fc_path (FreeCAD Path)
  drawing/       hlr (planos → SVG/PDF)
  ai/            mcp_server, feature_dsl, repair, optimize
  assembly/      component, joint, solve, interference
  plugins/       registry
  ui/            viewport (cubo de vistas, planos, picking), sketcher, app, inspector,
                 timeline, start
  paths.py       rutas a motores (env-overridable)
  bridge_freecad.py  geometría headless vía freecadcmd
  pipeline.py    mallado + deck CalculiX + solve + verificación
  frd.py         lector de resultados .frd (columnas fijas)
examples/        casos verificables (viga_m1.py, viga_parametrica.py, viga_m6.py, viga_m7.py,
                 ensamble_m8.py)
tests/           suite unittest (602 tests)
odd/tasks/       feature docs M1–M13 (especificación y evidencia)
docs/            PLAN-MAESTRO, CONVENCIONES, EJECUCION, GUIA-RAPIDA
```

## Hitos

Ver `docs/PLAN-MAESTRO.md` y `docs/EJECUCION.md`. Estado:

- **M1 (hecho)**: pipeline CAD → malla → FEA → post, verificado contra Navier.
- **M2 (hecho)**: núcleo — documento JSON `hk3d/1`, grafo DAG + recompute
  incremental, `TopoId` (solución al TNP), `geometry_hash` dorado, `History`
  undo/redo, kernel OCCT (OCP) con 16 operaciones. 116 tests.
- **M3 (hecho)**: croquis con solver, 9 features base, STEP con reimport
  validado y **viga M1 modelada 100 % con el grafo de features**
  (`examples/viga_parametrica.py`). 183 tests.
- **M4 (hecho)**: UI desktop PySide6 + PyVista — viewport con picking `Ref`/`TopoId`,
  timeline con scrub, panel de croquis, inspector de parámetros, medir/sección/explosión,
  árbol de documento; la viga M3 se arma **con el mouse** (247 tests).
- **M5 (hecho)**: FEA por intención — `Study` con cargas/apoyos por `Ref`, Gmsh CLI por
  subproceso, refinamiento en fillets, `ccx` por subproceso, verificación vs Navier ±20 %,
  independencia de malla (percentil 99.9 nodal) e idealización automática viga B31
  (284 tests).
- **M6 (hecho)**: fabricación — STL/3MF, imprimibilidad (overhang/pared/puentes),
  OrcaSlicer CLI → G-code, CAM con FreeCAD Path por subproceso, planos HLR → SVG/PDF
  (326 tests); `examples/viga_m6.py` saca el G-code de la viga.
- **M7 (hecho)**: IA — servidor MCP propio (stdio, 6 herramientas), DSL de features
  paramétrico (rechaza malla), loop de reparación con el error real de recompute,
  optimización scipy con FEA en el loop; ejemplo `examples/viga_m7.py` (385 tests).
- **M8 (hecho)**: ensambles — componentes instanciados por `part_id` con placement,
  joints (revoluta/prismática/cilíndrica), interferencias por `common`, tabla de
  configuraciones y API de plugins. `examples/ensamble_m8.py` (428 tests).
- **M9–M11b (hecho)**: croquis estilo SolidWorks — herramientas de dibujo libre
  (ranura, polígono, elipse, recortar, desfase, espejo), cota con el mouse, croquis
  grande, planos XZ/YZ, croquis sobre cara, loft, sweep y revolve con eje arbitrario.
- **M12 (hecho)**: superficies y NURBS — `surface_loft`, `surface_sweep`, `thickness`
  (espesor de lámina → sólido), `surface_boolean`, `sew`, `nurbs_surface` y la entidad
  `nurbs` del croquis (puntos de control, grado, pesos). Números: loft 1600 mm²,
  espesor 1520/1680 mm³, sew de cubo 1000 mm³, NURBS cuadrática 128.078928 mm².
- **M13–M16 (hecho)**: UI de croquis y vista 3D — barra de iconos agrupada
  (Crear / Modificar / Restricciones), **Redondeo** (fillet) con arcos que cierran el
  contorno y extruyen (394.634954 mm² → 3946.34954 mm³), borrado visible (botón +
  Supr), planos XY/XZ/YZ seleccionables en la vista 3D, cubo de vistas rotulado con
  ejes X/Y/Z y esquinas → isométrica, alineación animada, órbita/paneo/zoom con el
  mouse y doble clic en un plano para alinear sin crear croquis (602 tests).

**M1–M16 completos.** Ver `docs/PLAN-MAESTRO.md` y `odd/tasks/`.
