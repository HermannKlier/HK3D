# -*- coding: utf-8 -*-
"""Tests de S7 (árbol de documento) de `hk3d/ui/app.py`.

Criterios observables (odd/tasks/hk3d-m4-ui.md, S7):
- `tree.items()` coincide exactamente con `hk3d/core/graph.py::topo_order(doc)`;
- seleccionar una feature en el árbol muestra sus `inputs` (`Ref` con `kind` y
  `topo_id`);
- seleccionar una `Ref` la resuelve por `TopoId.resolve`;
- una `Ref` rota aparece marcada con `BrokenReference` en el árbol;
- el árbol está sincronizado con la timeline (`MainWindow`).

Headless: el módulo fija `QT_QPA_PLATFORM=offscreen` **antes** de importar
PySide6, igual que `tests/test_ui_viewport.py`.

Depende de: hk3d/ui/app.py, hk3d/features/*, hk3d/core/{graph,model,topo_id}.py,
hk3d/kernel/{occ,shapes}.py y PySide6.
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
from hk3d.core.errors import BrokenReference  # noqa: E402
from hk3d.core.graph import recompute, topo_order  # noqa: E402
from hk3d.core.model import Document, Feature  # noqa: E402
from hk3d.core.topo_id import Ref  # noqa: E402
from hk3d.features.base import document_topo  # noqa: E402
from hk3d.kernel.occ import OccBackend  # noqa: E402
from hk3d.kernel.shapes import edge_length  # noqa: E402
from hk3d.ui.app import DocumentTree, MainWindow  # noqa: E402

#: Perfil de la caja (20 x 20 mm) y su profundidad (mm).
BOX_PROFILE = [[0.0, 0.0], [20.0, 0.0], [20.0, 20.0], [0.0, 20.0]]
BOX_DEPTH = 20.0


def build_order_document():
    """Documento donde el orden de creación difiere de `topo_order`.

    Se crea primero el `extrude` (que refiere al croquis) y después el croquis:
    `topo_order` devuelve `[sketch, extrude]`.
    """
    doc = Document(name="orden")
    sketch = Feature(type="sketch", name="Croquis", params={})
    extrude = Feature(
        type="extrude",
        name="Extrusión",
        params={"depth": 10.0},
        inputs=[Ref(sketch.id, "profile", "face")],
    )
    doc.add_feature(extrude)
    doc.add_feature(sketch)
    return doc, sketch, extrude


def build_fillet_document():
    """Caja 20³ + `fillet` con una `Ref` de arista válida (resuelve por TopoId)."""
    kernel = OccBackend()
    doc = Document(name="refs")
    box = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja 20",
            params={"profile": BOX_PROFILE, "depth": BOX_DEPTH},
        )
    )
    report = recompute(doc, kernel)
    topo = document_topo(doc)
    edge_id = topo.ids_of(report[box.id].shape, "edge")[0]
    fillet = doc.add_feature(
        Feature(
            type="fillet",
            name="Redondeo 2",
            params={"radius": 2.0},
            inputs=[Ref(box.id, edge_id, "edge")],
        )
    )
    recompute(doc, kernel)
    return doc, box, fillet, edge_id


def build_broken_document():
    """Caja 20³ + `fillet` con una `Ref` de arista que no existe (BrokenReference)."""
    kernel = OccBackend()
    doc = Document(name="roto")
    box = doc.add_feature(
        Feature(
            type="extrude",
            name="Caja 20",
            params={"profile": BOX_PROFILE, "depth": BOX_DEPTH},
        )
    )
    recompute(doc, kernel)
    broken_ref = Ref(box.id, box.id + ":extrude:e999", "edge")
    fillet = doc.add_feature(
        Feature(
            type="fillet",
            name="Redondeo roto",
            params={"radius": 2.0},
            inputs=[broken_ref],
        )
    )
    return doc, box, fillet, broken_ref


class _TreeTestCase(unittest.TestCase):
    """Base con QApplication offscreen creada una vez por la suite."""

    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets

        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        from PySide6 import QtWidgets

        for widget in QtWidgets.QApplication.topLevelWidgets():
            widget.close()


class DocumentTreeOrderTest(_TreeTestCase):
    """S7 — el árbol lista las features en el orden de `topo_order`."""

    def test_items_match_topo_order_even_when_creation_order_differs(self):
        kernel = OccBackend()
        doc, sketch, extrude = build_order_document()
        self.assertEqual(topo_order(doc), [sketch.id, extrude.id])
        self.assertNotEqual(list(doc.features), topo_order(doc))

        tree = DocumentTree(doc, kernel)
        self.assertEqual(tree.items(), topo_order(doc))
        self.assertEqual(tree.items(), [sketch.id, extrude.id])
        # el nodo raíz es el Documento y cuelga features -> Ref
        self.assertEqual(tree.topLevelItemCount(), 1)
        self.assertIn("Documento", tree.topLevelItem(0).text(0))
        root = tree.topLevelItem(0)
        self.assertEqual(root.childCount(), 2)
        self.assertEqual(root.child(0).data(0, 0x0100)["feature_id"], sketch.id)
        self.assertEqual(root.child(1).data(0, 0x0100)["feature_id"], extrude.id)


class DocumentTreeSelectionTest(_TreeTestCase):
    """S7 — seleccionar una feature muestra sus inputs y la Ref resuelve."""

    def setUp(self):
        self.kernel = OccBackend()
        self.doc, self.box, self.fillet, self.edge_id = build_fillet_document()
        self.tree = DocumentTree(self.doc, self.kernel)

    def test_select_feature_shows_its_inputs_with_kind_and_topo_id(self):
        selected = []
        self.tree.featureSelected.connect(selected.append)
        self.tree.select_feature(self.fillet.id)

        self.assertEqual(selected, [self.fillet.id])
        self.assertEqual(self.tree.selected_feature_id, self.fillet.id)
        inputs = self.tree.selected_inputs()
        self.assertEqual(len(inputs), 1)
        ref = inputs[0]
        self.assertEqual(ref.feature_id, self.box.id)
        self.assertEqual(ref.topo_id, self.edge_id)
        self.assertEqual(ref.kind, "edge")

        item = self.tree.feature_item(self.fillet.id)
        self.assertEqual(item.childCount(), 1)
        child = item.child(0)
        text = child.text(0) + " " + child.text(1) + " " + child.toolTip(0)
        self.assertIn("edge", text)
        self.assertIn(self.edge_id, text)
        self.assertNotIn("BrokenReference", text)

    def test_select_ref_resolves_by_topoid(self):
        resolved_refs = []
        self.tree.refResolved.connect(resolved_refs.append)
        self.tree.select_feature(self.fillet.id)
        ref = self.fillet.inputs[0]

        shape = self.tree.select_ref(ref)
        self.assertEqual(resolved_refs, [ref])
        self.assertIsNotNone(shape)
        self.assertIs(self.tree.last_resolved_shape, shape)
        self.assertEqual(self.tree.last_resolve_error, None)
        # la arista resuelta es una arista de la caja 20³ (largo 20 mm)
        self.assertAlmostEqual(edge_length(shape), BOX_DEPTH, delta=1e-6)

    def test_select_ref_in_the_widget_tree_resolves_through_selection(self):
        self.tree.select_feature(self.fillet.id)
        item = self.tree.feature_item(self.fillet.id)
        self.tree.setCurrentItem(item.child(0))
        self.assertIsNotNone(self.tree.last_resolved_shape)
        self.assertAlmostEqual(
            edge_length(self.tree.last_resolved_shape), BOX_DEPTH, delta=1e-6
        )
        self.assertEqual(self.tree.selected_ref.feature_id, self.box.id)
        self.assertEqual(self.tree.selected_ref.topo_id, self.edge_id)


class DocumentTreeBrokenRefTest(_TreeTestCase):
    """S7 — una Ref rota aparece marcada con BrokenReference."""

    def test_broken_ref_is_marked_in_tree_and_does_not_resolve(self):
        kernel = OccBackend()
        doc, box, fillet, broken_ref = build_broken_document()
        tree = DocumentTree(doc, kernel)

        self.assertEqual(tree.items(), topo_order(doc))
        broken = tree.broken_refs()
        self.assertEqual(len(broken), 1)
        self.assertEqual(broken[0]["topo_id"], broken_ref.topo_id)
        self.assertEqual(broken[0]["kind"], "edge")
        self.assertIn("BrokenReference", broken[0]["message"])

        tree.select_feature(fillet.id)
        item = tree.feature_item(fillet.id)
        self.assertEqual(item.childCount(), 1)
        child_text = item.child(0).text(0) + " " + item.child(0).text(1)
        self.assertIn("BrokenReference", child_text)
        self.assertIs(tree.is_reference_broken(broken_ref), True)

        # seleccionar la Ref rota no lanza: deja el error expuesto
        errors = []
        tree.referenceBroken.connect(errors.append)
        self.assertIsNone(tree.select_ref(broken_ref))
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], BrokenReference)
        self.assertIsNone(tree.last_resolved_shape)
        self.assertIn("BrokenReference", tree.last_resolve_error)
        with self.assertRaises(BrokenReference):
            tree.resolve(broken_ref)
        # la feature rota sigue en el documento
        self.assertIn(fillet.id, doc.features)


class DocumentTreeTimelineSyncTest(_TreeTestCase):
    """S7 — árbol y timeline sincronizados en `MainWindow`."""

    def test_tree_and_timeline_stay_synchronized(self):
        kernel = OccBackend()
        doc, box, fillet, _edge_id = build_fillet_document()
        window = MainWindow(doc, kernel)
        self.addCleanup(window.close)

        self.assertEqual(window.tree.items(), topo_order(doc))
        self.assertEqual(window.timeline.features(), topo_order(doc))

        # mover la barra de la timeline se refleja en el árbol
        window.timeline.set_position(1)
        self.assertEqual(window.tree.position, 1)
        window.timeline.set_position(2)
        self.assertEqual(window.tree.position, 2)

        # seleccionar una feature en el árbol la selecciona en la timeline
        window.tree.select_feature(fillet.id)
        self.assertEqual(window.timeline.selected_feature_id, fillet.id)
        self.assertEqual(window.inspector.selected_feature(), fillet.id)

        # seleccionar una feature en la timeline la selecciona en el árbol
        window.timeline.select_feature(box.id)
        self.assertEqual(window.tree.selected_feature_id, box.id)
        self.assertEqual(window.inspector.selected_feature(), box.id)


if __name__ == "__main__":
    unittest.main()
