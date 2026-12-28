# -*- coding: utf-8 -*-
"""Tests del historial por snapshot content-addressed en SQLite (S6)."""

import os
import tempfile
import unittest

from hk3d.core.history import History
from hk3d.core.model import Document, Feature


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hist = History(self.tmp.name)
        self.addCleanup(self.hist.close)

    def _doc_v0(self):
        return Document(name="viga", parameters={"L": 254.0, "H": 25.4}, id="00000000-0000-4000-8000-0000000000d0")

    def test_sqlite_lives_in_workdir(self):
        self.hist.snapshot(self._doc_v0())
        path = os.path.join(self.tmp.name, "history.sqlite")
        self.assertTrue(os.path.exists(path))
        self.assertEqual(os.listdir(self.tmp.name), ["history.sqlite"])

    def test_spec_undo_redo_sequence(self):
        doc = self._doc_v0()
        v0 = doc.to_dict()
        v1 = self.hist.snapshot(doc)
        doc.add_feature(Feature(type="box", params={"L": "L", "H": "H"}))
        v2 = self.hist.snapshot(doc)
        self.assertNotEqual(v1, v2)
        self.assertEqual(self.hist.list_versions(), [v1, v2])

        after_undo = self.hist.undo(v2)
        self.assertEqual(after_undo.to_dict(), v0)
        after_undo_2 = self.hist.undo(v1)  # ya en la primera versión: queda en v0
        self.assertEqual(after_undo_2.to_dict(), v0)
        after_redo = self.hist.redo(v1)
        self.assertEqual(after_redo.to_dict(), doc.to_dict())
        self.assertEqual(len(after_redo.features), 1)
        self.assertEqual(self.hist.redo(v2).to_dict(), doc.to_dict())  # ya en la última

    def test_restore_missing_version_raises_key_error(self):
        self.hist.snapshot(self._doc_v0())
        with self.assertRaises(KeyError):
            self.hist.restore("version-inexistente")
        with self.assertRaises(KeyError):
            self.hist.undo("version-inexistente")
        with self.assertRaises(KeyError):
            self.hist.redo("version-inexistente")

    def test_same_dict_gives_same_version_id_and_no_duplicate(self):
        a = self._doc_v0()
        b = Document.from_dict(a.to_dict())
        v1 = self.hist.snapshot(a)
        v2 = self.hist.snapshot(b)
        self.assertEqual(v1, v2)
        self.assertEqual(self.hist.list_versions(), [v1])

    def test_version_id_is_content_addressed_across_workdirs(self):
        other_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(other_tmp.cleanup)
        other = History(other_tmp.name)
        self.addCleanup(other.close)
        doc = self._doc_v0()
        self.assertEqual(self.hist.snapshot(doc), other.snapshot(Document.from_dict(doc.to_dict())))

    def test_restore_returns_independent_document(self):
        doc = self._doc_v0()
        v1 = self.hist.snapshot(doc)
        restored = self.hist.restore(v1)
        self.assertEqual(restored.to_dict(), doc.to_dict())
        restored.add_feature(Feature(type="box"))
        restored.parameters["L"] = 1.0
        again = self.hist.restore(v1)
        self.assertEqual(again.to_dict(), doc.to_dict())
        self.assertEqual(again.parameters, {"L": 254.0, "H": 25.4})

    def test_versions_persist_across_history_instances(self):
        doc = self._doc_v0()
        v1 = self.hist.snapshot(doc)
        doc.add_feature(Feature(type="box"))
        v2 = self.hist.snapshot(doc)
        self.hist.close()
        fresh = History(self.tmp.name)
        self.addCleanup(fresh.close)
        self.assertEqual(fresh.list_versions(), [v1, v2])
        self.assertEqual(fresh.restore(v1).to_dict(), self._doc_v0().to_dict())

    def test_snapshot_does_not_attach_state_to_document(self):
        doc = self._doc_v0()
        before = set(vars(doc))
        self.hist.snapshot(doc)
        self.hist.restore(self.hist.snapshot(doc))
        self.assertEqual(set(vars(doc)), before)

    def test_versions_are_listed_in_creation_order(self):
        doc = self._doc_v0()
        ids = []
        for i in range(3):
            doc.parameters["n"] = float(i)
            ids.append(self.hist.snapshot(doc))
        self.assertEqual(self.hist.list_versions(), ids)
        self.assertEqual(len(set(ids)), 3)


if __name__ == "__main__":
    unittest.main()
