# -*- coding: utf-8 -*-
"""Pantalla de inicio estilo Fusion: "¿Qué deseás crear?".

Tarjetas para elegir el tipo de trabajo:

- **Diseño de piezas**: documento nuevo vacío (croquis + features + FEA + STEP/STL).
- **Abrir ejemplo (viga 254 mm)**: carga `ejemplos/viga_m3.hk3d`.
- **Diseño de ensamble** y **Dibujo**: por ahora deshabilitadas ("próximamente");
  el ensamble y el plano existen en el núcleo (`hk3d/assembly`, `hk3d/drawing`)
  pero todavía no tienen interfaz propia.

Funciona en `QT_QPA_PLATFORM=offscreen` (es un `QDialog` común).
"""

from PySide6 import QtCore, QtWidgets

#: (clave, título, descripción, habilitada)
TARJETAS = (
    ("part", "Diseño de piezas",
     "Modelá una pieza: croquis, features, FEA y export a STEP / STL.", True),
    ("assembly", "Diseño de ensamble",
     "Componentes, joints e interferencias (núcleo M8, sin UI todavía).", False),
    ("drawing", "Dibujo",
     "Plano técnico con vistas y cotas (núcleo HLR → SVG/PDF, sin UI todavía).", False),
    ("example", "Abrir ejemplo: viga 254 mm",
     "Carga ejemplos/viga_m3.hk3d (croquis + extrusión).", True),
)

#: Texto del selector de unidades (HK3D trabaja en mm / g internamente).
UNIDADES_TEXTO = "milímetro (mm), gramo (g)"


class StartDialog(QtWidgets.QDialog):
    """Diálogo "¿Qué deseás crear?" con tarjetas, estilo inicio de Fusion."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("HK3D — ¿Qué deseás crear?")
        self.kind = None
        self.botones = {}

        layout = QtWidgets.QVBoxLayout(self)
        titulo = QtWidgets.QLabel("¿Qué deseás crear?", self)
        fuente = titulo.font()
        fuente.setPointSize(16)
        fuente.setBold(True)
        titulo.setFont(fuente)
        layout.addWidget(titulo)

        fila = QtWidgets.QHBoxLayout()
        for clave, nombre, descripcion, habilitada in TARJETAS:
            boton = QtWidgets.QPushButton("%s\n\n%s" % (nombre, descripcion), self)
            boton.setMinimumSize(210, 140)
            boton.setEnabled(bool(habilitada))
            if not habilitada:
                boton.setToolTip("Próximamente")
            boton.clicked.connect(
                lambda _checked=False, _clave=clave: self.choose(_clave)
            )
            self.botones[clave] = boton
            fila.addWidget(boton)
        layout.addLayout(fila)

        unidades = QtWidgets.QLabel("Sistema de unidades: %s" % UNIDADES_TEXTO, self)
        layout.addWidget(unidades)

        pie = QtWidgets.QHBoxLayout()
        pie.addStretch(1)
        self.boton_cancelar = QtWidgets.QPushButton("Cancelar", self)
        self.boton_cancelar.clicked.connect(self.reject)
        pie.addWidget(self.boton_cancelar)
        layout.addLayout(pie)

    @QtCore.Slot(str)
    def choose(self, kind):
        """Elige una tarjeta habilitada y cierra el diálogo con Accept."""
        boton = self.botones.get(kind)
        if boton is None or not boton.isEnabled():
            return None
        self.kind = str(kind)
        self.accept()
        return self.kind

    @classmethod
    def ask(cls, parent=None):
        """Muestra el diálogo y devuelve la clave elegida (o None si cancela)."""
        dialogo = cls(parent)
        if dialogo.exec() == QtWidgets.QDialog.Accepted:
            return dialogo.kind
        return None
