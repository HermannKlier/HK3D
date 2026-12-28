# HK3D — Plan de ejecución (índice para ejecutores)

Lee primero `docs/CONVENCIONES.md`. La visión y el porqué están en
`docs/PLAN-MAESTRO.md`. Acá está el orden de trabajo y las interfaces entre
hitos. Cada hito tiene su feature doc con Specs `S#` y tareas `T#`:

| Hito | Feature doc | Depende de | Estado |
|---|---|---|---|
| M1 | `odd/tasks/hk3d-m1-pipeline.md` | — | **hecho** (FreeCAD→Gmsh→CalculiX→post) |
| M2 | `odd/tasks/hk3d-m2-nucleo.md` | M1 | pendiente |
| M3 | `odd/tasks/hk3d-m3-features.md` | M2 | pendiente |
| M4 | `odd/tasks/hk3d-m4-ui.md` | M3 | pendiente |
| M5 | `odd/tasks/hk3d-m5-fea-intencion.md` | M1, M3 | pendiente |
| M6 | `odd/tasks/hk3d-m6-fabricacion.md` | M3 | pendiente |
| M7 | `odd/tasks/hk3d-m7-ia.md` | M3, M5 | pendiente |
| M8 | `odd/tasks/hk3d-m8-ensambles.md` | M4 | pendiente |

## Cómo se entrega un hito

1. Abrir su feature doc y leer `## Specs` y `## Tasks` hasta el final.
2. Implementar tarea por tarea, test-first (ver Convenciones §4).
3. Correr la suite completa: `.venv/bin/python -m unittest discover -s tests -v`.
4. Agregar una línea `L<n>` en `## Log` con la evidencia real.
5. Reportar: qué se hizo, salidas, specs cubiertos, bloqueos.

## Estructura de paquetes (objetivo final)

```
hk3d/
  core/      model.py graph.py topo_id.py parameters.py serialize.py history.py errors.py units.py
  kernel/    backend.py occ.py shapes.py step.py
  sketch/    entities.py solver.py
  features/  base.py extrude.py revolve.py fillet.py shell.py chamfer.py boolean.py hole.py pattern.py mirror.py
  fea/       study.py mesher.py solver.py results.py verify.py intent.py
  io/        stl.py threemf.py dxf.py
  ui/        app.py viewport.py timeline.py sketcher.py inspector.py
  ai/        mcp_server.py feature_dsl.py
  assembly/  components.py joints.py interference.py   (M8)
  plugins/   registry.py api.py                        (M8)
  core/      config.py                                (M8: configuraciones/tablas)
  paths.py bridge_freecad.py pipeline.py frd.py   (M1, se mantienen; M5 los envuelve)
tests/       test_<área>_<tema>.py
examples/    viga_m1.py  (M3: ejemplo parametrico)
docs/        PLAN-MAESTRO.md CONVENCIONES.md EJECUCION.md
odd/tasks/   hk3d-mN-<nombre>.md
```

## Interfaces clave (contratos entre hitos — no cambiar sin actualizar el doc)

### `hk3d/core/model.py`
```python
class Repository:            # contenedor en memoria
    repo_id: str
    def __init__(self, name: str) -> None: ...

class Document:              # documento de diseño
    id: str                  # uuid4
    name: str
    parameters: dict[str, float]      # nombre -> valor en unidades internas (mm, deg, N, MPa)
    features: dict[str, "Feature"]    # id (uuid) -> Feature, en orden de creación
    version: int
    def add_feature(self, feat: "Feature") -> "Feature": ...
    def remove_feature(self, feat_id: str) -> None: ...
    def to_dict(self) -> dict: ...
    @classmethod
    def from_dict(cls, data: dict) -> "Document": ...

class Feature:
    id: str
    type: str                # "extrude" | "fillet" | ...
    params: dict             # incluye expresiones como "L/2"
    inputs: list["Ref"]      # referencias a geometría de otras features
    def to_dict(self) -> dict: ...
```

### `hk3d/core/topo_id.py`
```python
@dataclass(frozen=True)
class Ref:                   # referencia estable a una sub-forma
    feature_id: str
    topo_id: str             # id persistente de la cara/arista/vértice
    kind: str                # "face" | "edge" | "vertex"

class TopoId:                # emisor y resolvedor de ids persistentes
    def register(self, shape, feature_id: str) -> None: ...
    def ids_of(self, shape, kind: str) -> list[str]: ...
    def resolve(self, feature_id: str, topo_id: str) -> object: ...  # -> TopoDS_Shape
```
Regla: `resolve` devuelve el shape o lanza `BrokenReference` (nunca un shape
distinto en silencio).

### `hk3d/core/serialize.py`
```python
def save(doc: Document, path) -> None
def load(path) -> Document
```
Formato: JSON UTF-8, `{"format": "hk3d/1", "document": {...}}`.

### `hk3d/core/history.py`
```python
class History:
    def snapshot(self, doc: Document) -> str      # devuelve version id
    def list_versions(self) -> list[str]
    def restore(self, version_id: str) -> Document
```

### `hk3d/kernel/backend.py`
Protocolo (no clase concreta): operaciones que todo backend debe exponer
(`make_box`, `extrude_profile`, `revolve_profile`, `fillet`, `shell`,
`chamfer`, `boolean`, `hole`, `pattern`, `mirror`, `validate`, `volume`,
`center_of_mass`, `export_step`, `import_step`, `tessellate`).
Implementación concreta: `hk3d/kernel/occ.py` sobre OCP.

### `hk3d/features/base.py`
```python
class FeatureImpl:           # cada tipo de feature implementa esto
    type: str
    def apply(self, ctx: "ApplyContext") -> "Result": ...
```
`ApplyContext` da acceso a: `doc`, `input_shapes`, `kernel`, `params` (evaluados).

### `hk3d/fea/study.py`
```python
class Study:
    id: str
    name: str
    feature_ids: list[str]           # cuerpo(s) a analizar
    loads: list[dict]                # {"type": "force", "ref": Ref, "value": N, "dir": [x,y,z]}
    supports: list[dict]             # {"ref": Ref, "dofs": [1,2,3]}
    material: str                    # "A36"
    mesh_size: float | None
    result: dict | None
    def run(self) -> dict: ...       # {u_max_mm, mises_max_mpa, sf, verification}
```

### `hk3d/pipeline.py` (M1, se mantiene)
`generar_viga`, `mallar_y_escribir_deck`, `resolver`, `leer_resultados`, `run_m1`
(y el parser `hk3d/frd.py`). M5 agrega `hk3d/fea/` y migra el mallado a subproceso.

## Definition of Done de un hito

- Todos los `S#` de su feature doc tienen test o comando que lo demuestra.
- Suite completa verde: `.venv/bin/python -m unittest discover -s tests -v`.
- `## Log` del feature doc actualizado con la evidencia real.
- Reporte final con: hecho, comandos y salidas, specs cubiertos, deuda/bloqueos.
- `mem_save` del hito en proyecto HK3D.
