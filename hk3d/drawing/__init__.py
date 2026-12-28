# -*- coding: utf-8 -*-
"""Planos técnicos de HK3D (M6: S5).

`hk3d/drawing/hlr.py` proyecta las aristas visibles y ocultas de un shape con
`HLRBRep_Algo` / `HLRBRep_HLRToShape` de OCCT (en proceso, LGPL con excepción)
y escribe el plano en SVG y PDF con vistas ortográficas (frente, planta,
perfil), cotas de la caja envolvente y escala.
"""

from . import hlr  # noqa: F401

__all__ = ["hlr"]
