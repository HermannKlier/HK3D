# HK3D M1 — Pipeline headless CAD → malla → FEA → post-proceso

Feature: primera parte de la app propia de modelado 3D / mallado / simulación de esfuerzos sobre FreeCAD como motor (decisión del usuario). M1 valida el stack punta a punta **sin UI**: geometría paramétrica con `freecadcmd`, mallado con Gmsh (kernel OCC, Python API), solve con CalculiX `ccx` (bundled en FreeCAD), post-proceso con meshio + numpy, y verificación contra solución analítica de Navier.

Alcance M1: viga en voladizo (cantilever), carga puntual en punta, acero lineal elástico.
Fuera de alcance M1 (hitos posteriores): UI, CAM/trayectorias CNC, slicing para impresión 3D, estudios no lineales, importación STEP externa.

## Specs

- **S1 — Modelado 3D headless**: la app genera la geometría paramétrica vía `freecadcmd` (FreeCAD 26.3 como motor, proceso aparte, sin GUI) y exporta STEP. Evidencia esperada: `vol_mm3 163870.6` para la viga de referencia 254×25.4×25.4 mm.
- **S2 — Mallado**: Gmsh importa el STEP con kernel OpenCASCADE, malla en tetraedros de 2.º orden (C3D10), define conjuntos físicos (cara de empotramiento x=0, cara de punta x=L, volumen) y escribe el `.inp` para CalculiX.
- **S3 — Simulación de esfuerzos con verificación**: CalculiX resuelve el caso estático lineal; el post-proceso reporta `u_max` y `mises_max`; el caso debe reproducir la solución de Navier del cantilever (δ = PL³/3EI, σ = PL(h/2)/I) dentro de ±20% (tet10 en flexión). Para la viga de referencia (P=1000 N, E=200 GPa): δ ≈ 0.787 mm, σ ≈ 93.0 MPa, SF vs A36 ≈ 2.7.

## Tasks

| ID | Spec | Ruta | Commit |
| --- | --- | --- | --- |
| T1 | — | Crear este documento de feature | — (HK3D sin git) |
| T2 | S1 | `hk3d/paths.py` + `hk3d/bridge_freecad.py` (freecadcmd) | — |
| T3 | S2 | `hk3d/pipeline.py::mesh_and_deck` (gmsh API + writer .inp) | — |
| T4 | S3 | `hk3d/pipeline.py::run_ccx` + `read_results` (meshio) | — |
| T5 | S1-S3 | `examples/viga_m1.py` caso completo con checks; venv `.venv` (gmsh, numpy, meshio) | — |
| T6 | — | `README.md` + registro en memoria | — |

## Log

- **L1** (usuario, verbatim): "en esta computadora se encuentra instalado freeCAD, fusion, calculix, gmsh pero me interesaría trabajar en nuestra propia aplicación para modelado 3D, mallado, simulación de esfuerzos, exportación a impresoras 3D, CAD CAM, bien ahora he escuchado mucho de una app o complemento llamado REA para hacer una ingeniería inversa analizando los software mencinados para crear nuestro própia aplicación, es posible? que tenemos que hacer"
- **L2** (usuario, decisión): elige "App sobre FreeCAD como motor (freecadcmd + UI propia)". M1 = pipeline headless validado antes de construir UI. REA descartado para clonar software propietario (Fusion); legítimo solo para interoperabilidad de formatos, no es parte de M1.
- **L3** (hallazgo, verificación de bridges): FreeCAD 26.3.0 con `freecadcmd` headless OK; `ccx` 2.23 bundled en `/Applications/FreeCAD.app/Contents/Resources/bin/ccx` OK; Gmsh 5.0 malla STEP con kernel OCC OK (brew + pip). El wrapper `python` del bundle NO expone `FreeCAD` — el bridge correcto es `freecadcmd script.py`.
- **L4** (hallazgos de implementación, M1): (a) los grupos físicos 2D de Gmsh hacen que su writer `.inp` emita elementos de tensión plana y CalculiX los rechaza → no crearlos; los NSET se arman desde la conectividad de caras vía API; (b) `getCenterOfMass` devuelve tupla y `getNodesForPhysicalGroup` devuelve 2 valores (API Gmsh 5.0); (c) meshio no lee `.frd` de CalculiX → parser propio en `hk3d/frd.py` (formato de columnas fijas, E12.5); (d) no hay `python@3.13` en brew (upgrade a 3.14) — el venv usa 3.14.
- **L5** (evidencia M1, corrida 2026-12-24): volumen STEP 163870.6 mm³ exacto; malla 12117 nodos tet10; u_max 0.790 mm vs Navier 0.787 (0.4%); mises 100.21 MPa vs 93.0 (7.8%, concentración en cara cargada); ambos checks S3 PASAN con tolerancia ±20%. **M1 VEREDICTO: OK.**
