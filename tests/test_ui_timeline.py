# -*- coding: utf-8 -*-
"""Tests de S3 (timeline de features con scrub) de `hk3d/ui/timeline.py`.

Criterios observables (odd/tasks/hk3d-m4-ui.md, S3):
- la timeline lista las features en el orden de `hk3d/core/graph.py::topo_order`;
- en un documento de 4 features, `set_position(2)` muestra la geometría cuyo
  `geometry_hash` coincide con el de un documento truncado a esas 2 features;
- `set_position(4)` restaura el `geometry_hash` dorado original;
- el `to_dict()` del documento abierto no cambia al mover la barra;
- arrastrar la barra sobre una feature con `BrokenReference` muestra el error
  en la timeline y no borra la feature.

Headless: el módulo fija `QT_QPA_PLATFORM=offscreen` **antes** de importar
PySide6, igual que `tests/test_ui_viewport.py`.

Depende de: hk3d/ui/timeline.py, hk3d/core/{graph,model,topo_id}.py,
hk3d/kernel/occ.py, hk3d/features/* y PySide6.
"""

import os
import sys
import unittest

# Headless antes de cualquier import de Qt (ver docstring del módulo).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import hk3d.features  # noqa: E402,F401  (registra croquis y las 9 features)
from hk3d.core.graph import topo_order  # noqa: E402
from hk3d.core.model import Document, Feature, geometry_hash  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.ui.timeline import Timeline  # noqa: E402

#: Perfiles de las dos cajas (20 x 20 mm) que se fusionan y su profundidad (mm).
BOX_PROFILE = [[0.0, 0.0], [20.0, 0.0], [20.0, 20.0], [0.0, 20.0]]
BOX_PROFILE_2 = [[10.0, 0.0], [30.0, 0.0], [30.0, 20.0], [10.0, 20.0]]
BOX_DEPTH = 20.0


def _base_four_features(doc):
    """Caja 1 + caja 2 + boolean fuse + fillet (4 features válidas encadenadas)."""
    box = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja 20",
            params={"profile": BOX_PROFILE, "depth": BOX_DEPTH},
        )
    )
    box2 = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja 20 desplazada",
            params={"profile": BOX_PROFILE_2, "depth": BOX_DEPTH},
        )
    )
    fuse = doc.add_feature(
        Feature(
            type="boolean",
            name="Unión",
            params={"operation": {"kind": "fuse"}},
            inputs=[Ref(box.id, "body", "face"), Ref(box2.id, "body", "face")],
        )
    )
    fillet = doc.add_feature(
        Feature(
            type="fillet",
            name="Redondeo 1",
            params={"radius": 1.0},
            inputs=[Ref(fuse.id, "body", "face")],
        )
    )
    return [box.id, box2.id, fuse.id, fillet.id]


def build_four_feature_document():
    """Documento válido de 4 features encadenadas (dos cajas, unión, redondeo)."""
    doc = Document(name="cuatro features")
    ids = _base_four_features(doc)
    return doc, ids


def build_broken_feature_document():
    """Documento de 4 features donde la última referencia una feature inexistente."""
    doc = Document(name="roto")
    b1 = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja 20",
            params={"profile": BOX_PROFILE, "depth": BOX_DEPTH},
        )
    )
    b2 = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja 20 desplazada",
            params={"profile": BOX_PROFILE_2, "depth": BOX_DEPTH},
        )
    )
    fuse_feature = doc.add_feature(
        Feature(
            type="boolean",
            name="Unión",
            params={"operation": {"kind": "fuse"}},
            inputs=[Ref(b1.id, "body", "face"), Ref(b2.id, "body", "face")],
        )
    )
    broken = doc.add_feature(
        Feature(
            type="fillet",
            name="Rota",
            params={"radius": 1.0},
            inputs=[Ref("00000000-0000-4000-8000-000000000bad", "f0", "face")],
        )
    )
    return doc, [b1.id, b2.id, fuse_feature.id, broken.id]


def truncated_document(doc, count):
    """Copia de `doc` con solo las primeras `count` features en orden topológico."""
    order = topo_order(doc)
    copy = Document(
        name=doc.name,
        parameters=dict(doc.parameters),
        id=doc.id,
        version=doc.version,
    )
    for fid in order[:count]:
        copy.add_feature(Feature.from_dict(doc.features[fid].to_dict()))
    return copy


class _TimelineTestCase(unittest.TestCase):
    """Base con QApplication offscreen creada una vez por la suite."""

    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtWidgets

        for widget in QtWidgets.QApplication.topLevelWidgets():
            widget.close()


class TimelineScrubTest(_TimelineTestCase):
    """S3 — orden topo_order y scrub por estado sin destruir features."""

    def setUp(self):
        self.kernel = OccBackend()
        self.doc, self.ids = build_four_feature_document()
        self.golden = geometry_hash(self.doc, self.kernel)
        self.timeline = Timeline(self.doc, self.kernel)

    def test_features_follow_topo_order(self):
        self.assertEqual(self.timeline.features(), topo_order(self.doc))
        self.assertEqual(self.timeline.items(), topo_order(self.doc))
        self.assertEqual(self.timeline.features(), self.ids)
        self.assertEqual(self.timeline.count(), 4)
        self.assertEqual(self.timeline.position, 4)
        self.assertEqual(self.timeline.slider.value(), 4)

    def test_set_position_two_matches_truncated_document_hash(self):
        self.timeline.set_position(2)
        expected = geometry_hash(truncated_document(self.doc, 2), self.kernel)
        self.assertNotEqual(expected, self.golden)
        self.assertEqual(self.timeline.geometry_hash(), expected)
        self.assertEqual(self.timeline.position, 2)
        self.assertEqual(self.timeline.slider.value(), 2)
        self.assertEqual(len(self.timeline.view_document().features), 2)
        self.assertEqual(
            list(self.timeline.view_document().features), self.ids[:2]
        )

    def test_set_position_four_restores_golden_hash_without_touching_document(self):
        before = self.doc.to_dict()
        self.timeline.set_position(2)
        self.timeline.set_position(4)
        self.assertEqual(self.timeline.geometry_hash(), self.golden)
        self.assertEqual(self.doc.to_dict(), before)
        self.assertEqual(len(self.doc.features), 4)
        # la barra (slider) recorre las mismas posiciones sin mutar el documento
        self.timeline.slider.setValue(1)
        self.assertEqual(self.timeline.position, 1)
        self.timeline.slider.setValue(4)
        self.assertEqual(self.timeline.position, 4)
        self.assertEqual(self.timeline.geometry_hash(), self.golden)
        self.assertEqual(self.doc.to_dict(), before)

    def test_position_change_emits_view_document_and_position(self):
        positions = []
        views = []
        self.timeline.positionChanged.connect(positions.append)
        self.timeline.viewChanged.connect(views.append)
        self.timeline.set_position(2)
        self.assertEqual(positions, [2])
        self.assertEqual(len(views), 1)
        self.assertEqual(len(views[0].features), 2)
        self.assertEqual(self.timeline.error_text(), "")

    def test_set_position_clamps_out_of_range(self):
        self.timeline.set_position(-3)
        self.assertEqual(self.timeline.position, 0)
        self.assertEqual(len(self.timeline.view_document().features), 0)
        self.timeline.set_position(99)
        self.assertEqual(self.timeline.position, 4)
        self.assertEqual(self.timeline.geometry_hash(), self.golden)


class TimelineBrokenReferenceTest(_TimelineTestCase):
    """S3 — feature con BrokenReference muestra el error y no se borra."""

    def test_dragging_onto_broken_feature_shows_error_and_keeps_feature(self):
        kernel = OccBackend()
        doc, ids = build_broken_feature_document()
        before = doc.to_dict()
        timeline = Timeline(doc, kernel)

        # en la posición completa el error de la feature rota es visible
        self.assertIn("BrokenReference", timeline.error_text())
        self.assertIn("BrokenReference", timeline.error_label.text())
        self.assertEqual(timeline.features(), ids)
        self.assertEqual(len(doc.features), 4)

        # hasta la feature 3 el estado parcial es válido y el error desaparece
        timeline.set_position(3)
        self.assertEqual(timeline.error_text(), "")
        self.assertEqual(timeline.error_label.text(), "")
        self.assertEqual(len(timeline.view_document().features), 3)

        # arrastrar la barra sobre la feature rota vuelve a mostrar el error
        timeline.set_position(4)
        self.assertIn("BrokenReference", timeline.error_text())
        self.assertIn("BrokenReference", timeline.error_label.text())
        self.assertEqual(timeline.features(), ids)
        self.assertEqual(len(doc.features), 4)
        self.assertEqual(doc.to_dict(), before)
        # la fila rota queda marcada en la lista
        item = timeline.item_for(ids[3])
        self.assertIsNotNone(item)
        self.assertIn("BrokenReference", item.text() + " " + item.toolTip())


if __name__ == "__main__":
    unittest.main()
