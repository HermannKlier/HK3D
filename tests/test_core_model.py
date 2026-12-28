# -*- coding: utf-8 -*-
"""Tests del documento JSON hk3d/1 (S1): model.py y serialize.py."""

import json
import os
import tempfile
import unittest
import uuid

from hk3d.core.errors import InvalidFormat


def make_ref(feature_id, topo_id, kind="face"):
    """Crea un Ref real si hk3d/core/topo_id.py ya existe; si no, un doble con el mismo contrato."""
    Ref = None
    try:
        from hk3d.core.topo_id import Ref
    except Exception:
        Ref = None
    if Ref is not None:
        try:
            return Ref(feature_id=feature_id, topo_id=topo_id, kind=kind)
        except TypeError:
            try:
                return Ref(feature_id, topo_id, kind)
            except TypeError:
                pass

    class _Ref(object):
        def __init__(self, feature_id, topo_id, kind="face"):
            self.feature_id = feature_id
            self.topo_id = topo_id
            self.kind = kind

    return _Ref(feature_id, topo_id, kind)


def build_doc():
    """Documento de referencia del criterio S1: parameters L/H y 3 features encadenadas."""
    from hk3d.core.model import Document, Feature

    doc = Document(name="Viga en voladizo", parameters={"L": 254.0, "H": 25.4}, version=3)
    a = Feature(
        type="box",
        name="Caja base",
        params={"longitud": "L", "alto": "H", "ancho": "H"},
    )
    doc.add_feature(a)
    b = Feature(type="fillet", name="Redondeo", params={"radio": 2.0}, inputs=[make_ref(a.id, "face-2", "face")])
    doc.add_feature(b)
    c = Feature(
        type="boolean",
        name="Corte",
        params={"profundidad": "H/2"},
        inputs=[make_ref(a.id, "face-2", "face"), make_ref(b.id, "edge-1", "edge")],
    )
    doc.add_feature(c)
    return doc


class DocumentModelTest(unittest.TestCase):
    def test_document_defaults(self):
        from hk3d.core.model import Document

        doc = Document(name="pieza")
        self.assertEqual(uuid.UUID(doc.id).version, 4)
        self.assertEqual(doc.name, "pieza")
        self.assertEqual(doc.version, 0)
        self.assertEqual(doc.parameters, {})
        self.assertEqual(doc.features, {})
        self.assertIsInstance(doc.features, dict)

    def test_feature_defaults(self):
        from hk3d.core.model import Feature

        feat = Feature(type="box")
        self.assertEqual(uuid.UUID(feat.id).version, 4)
        self.assertEqual(feat.type, "box")
        self.assertEqual(feat.name, "box")
        self.assertEqual(feat.params, {})
        self.assertEqual(feat.inputs, [])

    def test_add_and_remove_feature_preserves_creation_order(self):
        from hk3d.core.model import Document, Feature

        doc = Document(name="orden")
        a = Feature(type="box", id="f-a")
        b = Feature(type="fillet", id="f-b", inputs=[make_ref(a.id, "face-0")])
        c = Feature(type="chamfer", id="f-c", inputs=[make_ref(b.id, "edge-0", "edge")])
        self.assertIs(doc.add_feature(a), a)
        doc.add_feature(b)
        doc.add_feature(c)
        self.assertEqual(list(doc.features), ["f-a", "f-b", "f-c"])
        self.assertIs(doc.features["f-b"], b)
        doc.remove_feature("f-b")
        self.assertEqual(list(doc.features), ["f-a", "f-c"])
        with self.assertRaises(KeyError):
            doc.remove_feature("f-b")

    def test_duplicate_feature_id_raises(self):
        from hk3d.core.model import Document, Feature

        doc = Document(name="dup")
        doc.add_feature(Feature(type="box", id="f-a"))
        with self.assertRaises(ValueError):
            doc.add_feature(Feature(type="box", id="f-a"))

    def test_to_dict_contract(self):
        doc = build_doc()
        data = doc.to_dict()
        self.assertEqual(set(data), {"id", "name", "version", "parameters", "features"})
        self.assertEqual(data["name"], "Viga en voladizo")
        self.assertEqual(data["version"], 3)
        self.assertEqual(data["parameters"], {"L": 254.0, "H": 25.4})
        self.assertIsInstance(data["features"], list)
        self.assertEqual(len(data["features"]), 3)
        first = data["features"][0]
        self.assertEqual(set(first), {"id", "type", "name", "params", "inputs"})
        self.assertEqual(first["type"], "box")
        self.assertEqual(first["params"]["longitud"], "L")
        self.assertEqual(data["features"][2]["inputs"][1]["topo_id"], "edge-1")
        self.assertEqual(data["features"][2]["inputs"][1]["kind"], "edge")

    def test_from_dict_is_inverse_of_to_dict(self):
        from hk3d.core.model import Document

        doc = build_doc()
        again = Document.from_dict(doc.to_dict())
        self.assertEqual(again.to_dict(), doc.to_dict())
        self.assertEqual(again.id, doc.id)
        self.assertEqual(list(again.features), list(doc.features))
        ref = again.features[list(doc.features)[2]].inputs[1]
        self.assertEqual((ref.feature_id, ref.topo_id, ref.kind), (list(doc.features)[1], "edge-1", "edge"))

    def test_result_carries_shape_and_metadata(self):
        from hk3d.core.model import Result

        res = Result(shape="s-opaco", feature_id="f-1", type="box", meta={"volume": 1.0})
        self.assertEqual(res.shape, "s-opaco")
        self.assertEqual(res.feature_id, "f-1")
        self.assertEqual(res.type, "box")
        self.assertEqual(res.meta, {"volume": 1.0})
        plain = Result("otro")
        self.assertEqual(plain.meta, {})

    def test_repository_ids_are_unique(self):
        from hk3d.core.model import Repository

        r1 = Repository("taller")
        r2 = Repository("taller")
        self.assertEqual(r1.name, "taller")
        self.assertEqual(uuid.UUID(r1.repo_id).version, 4)
        self.assertNotEqual(r1.repo_id, r2.repo_id)


class SerializeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "viga.hk3d")

    def _write(self, payload):
        with open(self.path, "w", encoding="utf-8") as fh:
            if isinstance(payload, str):
                fh.write(payload)
            else:
                json.dump(payload, fh)
        return self.path

    def test_spec_round_trip(self):
        from hk3d.core.serialize import load, save

        doc = build_doc()
        self.assertIsNone(save(doc, self.path))
        loaded = load(self.path)
        self.assertEqual(loaded.to_dict(), doc.to_dict())
        self.assertEqual(loaded.id, doc.id)
        self.assertEqual(loaded.name, doc.name)
        self.assertEqual(loaded.version, doc.version)
        self.assertEqual(loaded.parameters, {"L": 254.0, "H": 25.4})
        self.assertEqual(list(loaded.features), list(doc.features))

    def test_file_root_is_hk3d_1(self):
        from hk3d.core.serialize import save

        save(build_doc(), self.path)
        with open(self.path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(set(data), {"format", "document"})
        self.assertEqual(data["format"], "hk3d/1")
        self.assertIn("features", data["document"])

    def test_utf8_names_round_trip(self):
        from hk3d.core.model import Document
        from hk3d.core.serialize import load, save

        doc = Document(name="Viga — ñandú µm")
        save(doc, self.path)
        self.assertEqual(load(self.path).name, "Viga — ñandú µm")

    def test_load_rejects_other_format_with_path(self):
        from hk3d.core.serialize import load

        self._write({"format": "hk3d/2", "document": build_doc().to_dict()})
        with self.assertRaises(InvalidFormat) as cm:
            load(self.path)
        self.assertIn(self.path, str(cm.exception))

    def test_load_rejects_missing_format_with_path(self):
        from hk3d.core.serialize import load

        self._write({"document": build_doc().to_dict()})
        with self.assertRaises(InvalidFormat) as cm:
            load(self.path)
        self.assertIn(self.path, str(cm.exception))

    def test_load_rejects_invalid_json_with_path(self):
        from hk3d.core.serialize import load

        self._write("{esto no es json")
        with self.assertRaises(InvalidFormat) as cm:
            load(self.path)
        self.assertIn(self.path, str(cm.exception))

    def test_load_rejects_non_object_root_and_missing_document(self):
        from hk3d.core.serialize import load

        for payload in ([], "solo texto", {"format": "hk3d/1"}, {"format": "hk3d/1", "document": 5}):
            path = self._write(payload)
            with self.assertRaises(InvalidFormat, msg=repr(payload)) as cm:
                load(path)
            self.assertIn(path, str(cm.exception))

    def test_load_does_not_return_partial_document(self):
        from hk3d.core.serialize import load

        data = {"format": "hk3d/1", "document": build_doc().to_dict()}
        data["document"]["features"][1]["inputs"] = [{"topo_id": "sin-feature"}]
        self._write(data)
        with self.assertRaises(InvalidFormat):
            load(self.path)


if __name__ == "__main__":
    unittest.main()
