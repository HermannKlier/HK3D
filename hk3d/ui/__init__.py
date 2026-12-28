# -*- coding: utf-8 -*-
"""Capa de interfaz desktop de HK3D (M4): PySide6 + PyVista/VTK.

Módulos de la capa:

- `hk3d/ui/viewport.py`: viewport 3D (render PyVista/VTK, mapa triángulo →
  `TopoId`, picking que devuelve `Ref`) y herramientas de visualización (medir,
  sección, explosión) más el widget `ViewportWidget` embebible en un QMainWindow.
- `hk3d/ui/app.py`, `timeline.py`, `sketcher.py`, `inspector.py`: ventana
  principal, timeline con scrub, panel de croquis e inspector.

El paquete no importa nada al cargarse: cada módulo se importa por su ruta
(`from hk3d.ui.viewport import Viewport, ViewportWidget`) para no arrastrar
dependencias de Qt/VTK a los módulos que no las necesitan.

Depende de: PySide6 y pyvista (instalados solo en `.venv`, ver
`docs/CONVENCIONES.md` §1).
"""
