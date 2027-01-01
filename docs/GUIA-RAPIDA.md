# HK3D — guía rápida de la interfaz

## Arrancar

Doble clic en `HK3D.app` → pantalla de inicio **"¿Qué deseás crear?"**:

| Tarjeta | Qué hace |
|---|---|
| **Diseño de piezas** | documento nuevo vacío |
| **Abrir ejemplo: viga 254 mm** | carga `ejemplos/viga_m3.hk3d` |
| Ensamble / Dibujo | deshabilitadas (el núcleo existe, falta UI) |

También: `python -m hk3d.ui.app [documento.hk3d]` desde el venv.

## Anatomía de la ventana

- Izquierda arriba: **árbol del documento** (features y sus `Ref`) + **timeline** (scrub).
- Izquierda abajo: **panel de croquis** (lienzo 2D + **barra de iconos** agrupada en
  *Crear* / *Modificar* / *Restricciones* + *Distancia*, *Lados*, *Redondeo*, *Cota*).
- Centro: **viewport 3D** — clic en una cara = seleccionarla (*Ref* con `TopoId`);
  arriba a la derecha el **cubo de vistas** con caras rotuladas (SUPERIOR, FRONTAL,
  DERECHA…), esquinas clicables (→ vista isométrica), botón **casa** (→ isométrica) y la
  tríada de ejes X (rojo) / Y (verde) / Z (azul).
- Derecha: **inspector** (parámetros del documento y de la feature, aceptan expresiones: `L/2`).

### Navegar la vista 3D con el mouse

| Gesto | Efecto |
|---|---|
| **Arrastrar** (botón izquierdo, más de 3 px) | orbita alrededor de la pieza |
| **Shift + arrastrar** | panea (mueve foco y cámara) |
| **Rueda** | zoom ortográfico |
| **Clic en una cara del cubo** | la cámara viaja (animado) hasta esa vista |
| **Clic en una esquina del cubo** | vista isométrica desde esa esquina |
| **Clic en la casa** | isométrica por defecto |

## Hacer una pieza (de cero a STEP)

1. *Documento → Nuevo documento*
2. *Documento → Nuevo croquis* (o **elegí el plano en la vista 3D**, ver abajo). El
   croquis se abre en el panel 2D y la **vista 3D sigue visible**, orientada de frente al
   plano de trabajo; *Croquis → Croquis grande* agranda el lienzo si lo preferís.
3. Elegí una herramienta en la **barra de iconos** del panel (grupos *Crear*, *Modificar*,
   *Restricciones*) o en *Croquis → Herramienta de dibujo*:

| Herramienta | Cómo se usa |
|---|---|
| **Rectángulo** | 2 clics (esquinas opuestas) |
| **Rectángulo 3 puntos** | lado p1–p2 y el ancho con el 3.er clic (rectángulo girado) |
| **Línea** | 2 clics (si sale casi horizontal/vertical, agrega la restricción sola) |
| **Polilínea** | un clic por vértice; **doble clic** (o *Cerrar polilínea*) cierra |
| **Círculo** | clic en el centro + clic en el borde |
| **Arco** | 3 clics: centro, inicio, fin |
| **Punto** | 1 clic |
| **Polígono** | centro + vértice; lados en el campo **Lados** |
| **Ranura** | centro A, centro B, punto del radio |
| **Spline** | clics por los puntos; **doble clic** termina y cierra la curva |
| **Elipse** | centro, extremo del semieje mayor, semieje menor |
| **Recortar** | clic en una línea: la corta en sus intersecciones |
| **Desfase** | clic en línea/círculo → copia paralela a *Distancia* |
| **Espejo** | clic en una entidad → copia reflejada (eje X) |
| **Redondeo** | clic en dos líneas que comparten esquina → arco tangente (radio en el campo *Redondeo*, 5 mm por defecto) |
| **Seleccionar** | clic en un punto → **arrastrar** lo mueve; clic en una entidad la selecciona |

4. Los clics que caen cerca de un punto existente **se enganchan** (no duplican vértices).
5. **Cota**: herramienta *Cota* → clic en una línea, un círculo o en dos puntos → escribe el
   valor en el campo **Cota** y *Aplicar cota* (o Enter): la restricción se crea y **el croquis
   se acomoda** a la medida. Si el campo está vacío, acota con la medida actual.
6. Restricciones manuales: *Coincidencia*, *Horizontal*, *Vertical*, *Distancia*
   (clic en dos puntos; el valor sale de *Distancia*).
   **Borrar**: seleccioná una entidad o un punto con *Seleccionar* y usá el botón de
   **papelera** (grupo Modificar), la tecla **Supr**/**Backspace** o *Croquis → Borrar
   seleccionado*. Borrar un punto elimina las entidades que dependen de él.
7. **Croquis → Resolver croquis** → el panel dice *convergido · dof …*; si hay conflicto, lo
   informa y **no** toca el documento.
8. **Feature → Agregar extrusión** → sólido. (Una figura con **huecos**: dibujá el contorno
   exterior y un círculo adentro; la extrusión los respeta.)
9. **Inspector**: parámetros del documento (`L`, `B`, `H`, …) y de la feature (expresiones
   válidas: `L/2`, `2*T+1`). Cada cambio recomputa.
10. **Documento → Exportar STEP** (o desde el ejemplo: `python examples/viga_parametrica.py`).
    Para STL / G-code: `hk3d.io.export_stl` + `hk3d.cam.orca.slice_model` (ver `examples/viga_m6.py`).

## Elegir el plano de croquis en la vista 3D

- *Documento → **Elegir plano de croquis (vista 3D)*** (también en el menú *Croquis*):
  aparecen los tres **cuadrantes XY / XZ / YZ** en el viewport, etiquetados en su sector
  exterior.
- **Clic en un cuadrante** → se selecciona ese plano, se crea el croquis y la cámara
  **se alinea con la cara de trabajo** con un giro suave.
- **Doble clic en un cuadrante** → solo **alinea la vista** a ese plano, **sin** crear
  croquis (el modo de selección sigue activo para el clic siguiente).
- Atajos directos: *Documento → Nuevo croquis en plano XZ / YZ* (o XY por defecto).
- **Sobre una cara**: clic en una cara del viewport (queda seleccionada) y después
  *Documento → Nuevo croquis en la cara elegida*: el plano toma el centro y la normal de la
  cara, y la extrusión sale por esa normal.

## Atajos y detalles útiles

- Grilla automática (1/2/5·10ᵏ mm) y ejes; la vista tiene un mínimo de 100 mm de lado para
  que el zoom no se dispare al empezar a dibujar.
- *Croquis → Deshacer último trazo*, *Borrar seleccionado*.
- Doble clic sobre un punto de polilínea no crea un punto extra (snap).
- Errores de arranque de la app: `HK3D/hk3d-app.log`.

## FEA, fabricación e IA (por línea de comandos)

```sh
python examples/viga_m1.py     # pipeline clásico FreeCAD/Gmsh/CalculiX
python examples/viga_m6.py     # STL → imprimibilidad → G-code (OrcaSlicer)
python examples/viga_m7.py "viga de 300 mm que aguante 2 kN"
python examples/ensamble_m8.py # ensamble + interferencias + tabla de configuraciones
python -m hk3d.ai.mcp_server   # servidor MCP por stdio (6 herramientas)
```
