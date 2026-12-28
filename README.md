# HK3D

Aplicación propia de modelado 3D, mallado y simulación de esfuerzos (FEA),
con salida a impresión 3D y CAM. **Orquesta motores libres; no los reescribe:**

| Función | Motor | Estado |
|---|---|---|
| Geometría paramétrica / kernel B-rep | FreeCAD 26.3 headless (`freecadcmd`) | M1 |
| Mallado | Gmsh 5.0 (API Python, kernel OCC, tet10) | M1 |
| Solver FEA | CalculiX `ccx` 2.23 (bundled en FreeCAD) | M1 |
| Post-proceso | parser `.frd` propio + numpy | M1 |
| CAM (G-code CNC) | FreeCAD Path | hito posterior |
| Impresión 3D | OrcaSlicer / CuraEngine CLI | hito posterior |

## M1 — pipeline headless validado

Viga en voladizo 254×25.4×25.4 mm, carga de 1000 N en la punta, acero A36.

```
FreeCAD (STEP) → Gmsh (tet10) → CalculiX (estático lineal) → resultados
```

Verificación contra solución analítica de Navier (tolerancia ±20%):

| Magnitud | FEM | Navier | Error |
|---|---|---|---|
| Deflexión máx. | 0.790 mm | 0.787 mm | 0.4% |
| von Mises máx. | 100.2 MPa | 93.0 MPa | 7.8% |

## Uso

```sh
cd HK3D
source .venv/bin/activate
python examples/viga_m1.py            # M1: freecadcmd + Gmsh + CalculiX
python examples/viga_parametrica.py   # M3: croquis + extrude + STEP reimportado
python examples/viga_m6.py            # M6: STL → imprimibilidad → G-code (OrcaSlicer)
python examples/viga_m7.py "viga de 300 mm que aguante 2 kN"   # M7: NL → features → FEA
python examples/ensamble_m8.py        # M8: placa+pasador, joint y variante por tabla
python -m unittest discover -s tests  # 183 tests
```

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
  core/          model, graph, topo_id, history, units, parameters, serialize, errors
  kernel/        backend (Protocol), occ (OCP), shapes, step
  sketch/        entities, solver, feature
  features/      base + los 9 tipos de feature
  paths.py       rutas a motores (env-overridable)
  bridge_freecad.py  geometría headless vía freecadcmd
  pipeline.py    mallado + deck CalculiX + solve + verificación
  frd.py         lector de resultados .frd (columnas fijas)
examples/        casos verificables (viga_m1.py, viga_parametrica.py)
tests/           suite unittest (183 tests)
odd/tasks/       feature docs M1–M8 (especificación y evidencia)
docs/            PLAN-MAESTRO, CONVENCIONES, EJECUCION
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

**Plan M1–M8 completo.** Ver `docs/PLAN-MAESTRO.md`.
