# HK3D — Convenciones para ejecutores

Este documento es el contrato de trabajo para quien implemente (humano o modelo).
Léelo completo antes de tocar código. Si algo no está acá ni en el feature doc
del hito, **no lo inventes**: reporta la duda.

## 1. Entorno

- Directorio de trabajo: `/Users/hermannklier/Documents/APPIA/HK3D`
- No hay git. No commitees.
- Python del proyecto: `.venv/bin/python` (Python 3.14). No usar `python3` global.
- Motores externos (siempre por **subproceso**, ruta en `hk3d/paths.py`):
  - FreeCAD headless: `/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd`
  - CalculiX: `/Applications/FreeCAD.app/Contents/Resources/bin/ccx`
  - Gmsh CLI: `/opt/homebrew/bin/gmsh` (v5.0)
- Instalar paquetes solo dentro de `.venv`:
  `.venv/bin/pip install <pkg>` (si tu hito lo requiere y está listado en su spec).
- Dependencias del proyecto: `numpy`, `meshio`, `scipy` (M3+), `build123d` y
  `cadquery-ocp` (M2+), `pyvista` y `PySide6` (M4+).

## 2. Reglas de licencia (no negociables)

| Componente | Licencia | Cómo se usa |
|---|---|---|
| OCCT / OCP / build123d | LGPL-2.1 (con excepción) | enlazado en proceso, OK |
| FreeCAD | LGPL-2.1+ | **subproceso** `freecadcmd` |
| CalculiX ccx | GPL | **subproceso** |
| Gmsh | GPL-2.0+ | **subproceso CLI** (no `import gmsh` en código nuevo) |
| meshio, numpy, scipy, pyvista | MIT/BSD | en proceso |

Queda prohibido agregar `import gmsh` a módulos nuevos (M1 lo usaba; el spec M5
lo migra a CLI). Si dudás: subproceso.

## 3. Formato de trabajo

- Idioma: identificadores y código en inglés; comentarios, UI y docs en español
  (convención APPIA).
- Python ≥ 3.9 compatible (evitá sintaxis 3.10+ como `X | Y` en anotaciones).
- Cada módulo lleva docstring breve en español de qué hace y de qué depende.
- No reescribir archivos existentes más allá de lo que pide la tarea.
- No borrar estudios/ ni backups/ ni datos de usuario.
- Antes de usar una API de OCCT/OCP **verificá su nombre y firma** con:
  `.venv/bin/python -c "from OCP import BRepPrimAPI; print([n for n in dir(BRepPrimAPI) if 'Box' in n])"`
  y similar para el módulo que vayas a tocar. No asumas versiones viejas.

## 4. Verificación obligatoria

- Cada spec `S#` tiene un criterio de aceptación observable en su feature doc.
- Toda tarea entrega: (a) código, (b) test o comando que demuestre el criterio,
  (c) salida observada real pegada en el reporte.
- Tests: `unittest` stdlib, en `tests/`, corren con
  `.venv/bin/python -m unittest discover -s tests -v` desde `HK3D/`.
- Los tests no leen git ni rutas absolutas fijas; usan `tempfile` para temporales.
- Un test debe fallar (RED) antes de la implementación y pasar (GREEN) después.
- No se declara un spec "cumplido" sin salida de test o comando que lo pruebe.

## 5. Reporte de fin de tarea

Escribí en el feature doc (`odd/tasks/<hito>.md`) una línea en `## Log` con:
`- **L<n>** (evidencia): <comando> → <salida resumida>; specs cubiertos: S1, S2`.
Formato de respuesta al usuario: qué se hizo, comandos con su salida, specs
cubiertos, fallos o bloqueos, próximo paso.

## 6. Qué NO hacer

- No implementar hitos posteriores "de paso".
- No agregar dependencias fuera de las listadas sin justificarlo en el reporte.
- No reemplazar OCCT por un solver propio de geometría.
- No usar la UI de FreeCAD ni sus workbenches; solo su CLI como motor.
- No copiar código ni assets de Fusion 360.
- No editar `docs/PLAN-MAESTRO.md` (es la referencia del usuario).

## 7. Memoria

El hito se registra en Engram al cerrarse con `mem_save` (proyecto `HK3D`,
topic_key por hito, ej. `hk3d-m2-nucleo`): qué se hizo, decisiones, dónde,
qué se aprendió. Buscar antes con `mem_search` para no duplicar.
