# HK3D — Plan maestro: CAD 3D paramétrico con FEA integrado

Estado: propuesta (2026-12-24). Base: M1 validado (FreeCAD→Gmsh→CalculiX→post).
Objetivo: app de diseño 3D de piezas más completa que FreeCAD, con la
experiencia de Fusion 360 y prestaciones de análisis que Fusion cobra aparte.

## 1. Diagnóstico: por qué FreeCAD se queda corto

| Brecha | FreeCAD hoy | Fusion 360 |
|---|---|---|
| Naming topológico (TNP) | referencias a caras/aristas se rompen al cambiar aguas arriba | IDs persistentes resueltos |
| Modelo de datos | árbol de objetos por workbench, paradigmas mezclados | timeline única + modo directo + Form (T-Splines) |
| Ensambles | Assembly1/3/4 fragmentados | joints nativos unificados |
| Croquis | solver que "pelea" con el usuario, sin auto-restricciones plenas | solver + auto-constraints + snapping |
| FEA | banco Fem crudo: malla/BC manuales, sin idealización automática | simulación integrada (cloud), conectores, estudios guiados |
| CAM | Path limitado | HSM completo |
| Impresión 3D | export STL, sin chequeo de imprimibilidad | (n/a) |
| IA | no existe | conectores MCP (2026) |
| Datos | local, sin versionado | cloud con historial (lock-in) |
| API/plugins | Python acoplado a workbenches | API + marketplace |

## 2. Decisión de arquitectura

**Núcleo propio en Python sobre OCCT directo (OCP/build123d), NO sobre documentos
de FreeCAD.** FreeCAD queda solo como motor externo opcional (Path/CAM, importadores).
Razón: el modelo de datos y el naming son la diferencia; heredar el documento de
FreeCAD hereda su TNP y su árbol de workbenches.

Capas:

1. **Documento HK3D** (JSON + SQLite): `Part`/`Body`/`Feature`/`Sketch`/`Parameter`/
   `Component`/`Joint`/`Study`. Grafo de features (DAG), no lista lineal.
2. **Naming persistente** (nuestra solución al TNP): cada sub-forma (cara/arista/vértice)
   recibe un `TopoId` = (UUID de la feature que la creó, operación, índice) + firma
   geométrica (tipo de superficie, área/longitud, normal, hash de adyacencia). Al
   recomputar se re-empareja por proveniencia y luego por firma (matching voraz con
   tolerancia); si no hay match → referencia rota explícita con UI de reparación,
   nunca una selección silenciosa equivocada.
3. **Kernel**: OCCT 8.0.2 vía OCP (pip `cadquery-ocp`) + `build123d` como API
   algebraica. Booleanos, fillets, shell, sweep, loft, direct modeling (push/pull).
4. **Croquis**: solver 2D propio (scipy least-squares con Jacobiano analítico) para
   v1; evaluar `planegcs` (el solver de FreeCAD, LGPL) si hace falta más robustez.
5. **FEA**: pipeline M1 (Gmsh + CalculiX) con capa de "intención".
6. **UI**: PySide6 + PyVista/VTK (viewport con picking de caras/aristas, gizmos).
7. **IA**: servidor MCP propio + panel de chat; el LLM emite **grafo de features
   paramétrico** (no malla), se valida recomputando y con chequeos geométricos/FEA.

## 3. Ideas de prestaciones (lo que nos diferencia)

1. **TNP resuelto** con TopoId + reparación guiada. Es el dolor #1 de FreeCAD.
2. **FEA por intención**: el usuario elige cara de carga y cara de apoyo; HK3D
   infiere conectores (tornillo/contacto), refina malla en concentraciones, corre
   el solve, y **verifica contra solución analítica cuando la pieza es viga/lámina**.
   Reporte con mapa de SF y advertencias, no solo un contorno.
3. **Idealización automática lámina/viga**: partes de pared delgada se resuelven como
   shell/beam (10–100× más barato que sólido). FreeCAD no lo hace solo. Sinergia
   directa con el dominio APPIA (cañerías, recipientes, API 579/ASME VIII).
4. **Chequeo de independencia de malla** y **submodeling** (global viga/lámina →
   detalle sólido local).
5. **Optimización con FEA en el loop**: "más liviana sin pasar 200 MPa" →
   parámetros → solve → scipy → geometría, iterando sobre el grafo de features.
6. **Diseño generativo ligero**: topología sobre malla hex (algoritmo SIMP propio).
7. **Imprimibilidad antes de slicear**: overhang, pared mínima, puentes; perfil de
   OrcaSlicer por CLI; vista "Build it" con pasos.
8. **Copiloto IA verificado**: NL → grafo de features → recompute → si falla, el
   error vuelve al LLM y repara. Versionado con restauración (como Claude 3D Builds:
   Change / Parts / Edit by hand / Measure / Section / Explode / version restore).
9. **Local-first sin lock-in**: SQLite + blobs content-addressed, historial tipo git,
   branching. Fusion es cloud-only; nosotros no.
10. **Modelos como código con tests**: cada modelo paramétrico tiene hash geométrico
    dorado; un cambio que altera la geometría rompe el test. CAD con CI.
11. **Biblioteca de ingeniería**: materiales (con fy, E, ν, curva), perfiles, caños,
    tornillos, válvulas; tablas de configuración (variantes del diseño).
12. **Ensambles con joints** (revoluta, prismática, cilíndrica) y detección de
    interferencias.

## 4. Hitos

| Hito | Entrega | Criterio de aceptación |
|---|---|---|
| M2 | Documento + grafo de features + TopoId + kernel OCCT (OCP) | recompute determinista; cambiar un parámetro no rompe referencias; test de TNP con 3 casos de renombrado |
| M3 | Croquis (solver) + features base (extrude, revolve, fillet, shell, chamfer, boolean, pattern, hole, mirror) + STEP | viga M1 modelada 100% en HK3D; export STEP reimportable; suite de features verde |
| M4 | UI desktop: viewport, picking, timeline, croquis, medir/sección/explosión | el caso M3 se arma con el mouse, sin código |
| M5 | FEA por intención sobre el pipeline M1 | estudio viga: SF y u_max vs Navier ±20% desde la UI; malla de 2 tamaños |
| M6 | Fabricación: STL/3MF + imprimibilidad + OrcaSlicer CLI + Path CAM + planos (HLR→SVG/PDF) | G-code de la viga generado; chequeo de overhang reporta |
| M7 | Copiloto IA + MCP + NL→features + optimización | "viga de 300 mm que aguante 2 kN" produce modelo recomputable y FEA que pasa |
| M8 | Ensambles/joints + configuraciones + API de plugins | ensamble de 2 piezas con joint; variante por tabla de parámetros |

## 5. Riesgos y decisiones abiertas

- **Robustez OCCT**: no la superamos; mitigamos con validación geométrica tras cada
  operación (`BRepCheck`), fallback a operación no destructiva y reporte claro.
- **Licencias (crítico si HK3D se distribuye)**:
  - OCCT: LGPL-2.1 con excepción → enlazar OK.
  - FreeCAD: LGPL-2.1+ → usar como **subproceso** (freecadcmd) para no contaminar.
  - CalculiX `ccx`: GPL → **subproceso** (ya lo hacemos).
  - Gmsh: **GPL-2.0+** → el `import gmsh` de M1 enlaza libgmsh en proceso ⇒ obliga
    a GPL si se distribuye. Decisión: pasar a **Gmsh CLI por subproceso** (seguro)
    o aceptar GPL. M1 hoy usa el módulo Python.
  - meshio MIT; PyVista BSD; PySide6 LGPL.
- **Esfuerzo UI**: es el mayor costo real; M4 es el hito más largo.
- **SubD/T-Splines**: fuera de v1; NURBS box-modeling en M8+.

## 6. Referencia Anthropic (2026)

- **Claude 3D Builds** (beta, 21-dic-2026): describe → modelo 3D editable →
  simulación y stress test → export STL/3MF/STEP; herramientas Change/Parts/
  Edit by hand/Measure/Section/Explode/versiones. Límites: prueba de a una pieza,
  sin uniones/impactos, no modela relleno de impresión.
- **Conectores creativos** (28-abr-2026): Blender (Python API vía MCP),
  Autodesk Fusion, SketchUp. Modelo a seguir: exponer HK3D como **servidor MCP**
  para que un agente lo maneje, además del chat embebido.
- Nuestra ventaja: el LLM produce **geometría paramétrica con historia** y la
  validación es FEA real (CalculiX), no una estimación.
