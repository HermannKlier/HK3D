# -*- coding: utf-8 -*-
"""Tests del grafo de features (S2): topo_order y recompute incremental."""

import unittest

from hk3d.core.errors import BrokenReference, CycleError, Hk3dError
from hk3d.core.graph import (
    ApplyContext,
    recompute,
    register_impl,
    topo_order,
    unregister_impl,
)
from hk3d.core.model import Document, Feature, Result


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


class _Recorder(object):
    def __init__(self):
        self.applied = []


class _BoxImpl(object):
    type = "box"

    def __init__(self, rec):
        self.rec = rec

    def apply(self, ctx):
        self.rec.applied.append(ctx.feature.id)
        p = ctx.params
        return Result(shape=("box", p["L"], p["H"]), feature_id=ctx.feature.id, type=self.type)


class _FilletImpl(object):
    type = "fillet"

    def __init__(self, rec):
        self.rec = rec

    def apply(self, ctx):
        self.rec.applied.append(ctx.feature.id)
        src = list(ctx.input_shapes)[0]
        return Result(
            shape=("fillet", ctx.input_shapes[src], ctx.params["r"]),
            feature_id=ctx.feature.id,
            type=self.type,
        )


class _BooleanImpl(object):
    type = "boolean"

    def __init__(self, rec):
        self.rec = rec

    def apply(self, ctx):
        self.rec.applied.append(ctx.feature.id)
        shapes = tuple(ctx.input_shapes[k] for k in ctx.input_shapes)
        return Result(
            shape=("boolean", shapes, ctx.params["grow"]),
            feature_id=ctx.feature.id,
            type=self.type,
        )


def build_chain(rec, kernel):
    """Cadena del criterio S2: A=Box -> B=Fillet(Ref de A) -> C=Boolean(A, B)."""
    doc = Document(name="cadena", parameters={"L": 254.0, "H": 25.4, "K": 1.0})
    a = Feature(type="box", params={"L": "L", "H": "H"})
    doc.add_feature(a)
    b = Feature(type="fillet", params={"r": 2.0}, inputs=[make_ref(a.id, "face-0", "face")])
    doc.add_feature(b)
    c = Feature(
        type="boolean",
        params={"grow": "K"},
        inputs=[make_ref(a.id, "face-0", "face"), make_ref(b.id, "edge-1", "edge")],
    )
    doc.add_feature(c)
    impls = {"box": _BoxImpl(rec), "fillet": _FilletImpl(rec), "boolean": _BooleanImpl(rec)}
    return doc, a, b, c, impls


class TopoOrderTest(unittest.TestCase):
    def test_topo_order_chain_is_exactly_a_b_c(self):
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, object())
        self.assertEqual(topo_order(doc), [a.id, b.id, c.id])

    def test_topo_order_follows_dependencies_not_creation_order(self):
        doc = Document(name="invertida")
        c = Feature(type="boolean", id="f-c", inputs=[make_ref("f-a", "face-0"), make_ref("f-b", "edge-0", "edge")])
        b = Feature(type="fillet", id="f-b", inputs=[make_ref("f-a", "face-0")])
        a = Feature(type="box", id="f-a")
        doc.add_feature(c)
        doc.add_feature(b)
        doc.add_feature(a)
        self.assertEqual(topo_order(doc), ["f-a", "f-b", "f-c"])

    def test_topo_order_empty_document(self):
        self.assertEqual(topo_order(Document(name="vacio")), [])

    def test_topo_order_cycle_raises_with_ids_in_message(self):
        doc = Document(name="ciclo")
        a = Feature(type="box", id="f-a", inputs=[make_ref("f-b", "face-0")])
        b = Feature(type="fillet", id="f-b", inputs=[make_ref("f-a", "edge-0", "edge")])
        doc.add_feature(a)
        doc.add_feature(b)
        with self.assertRaises(CycleError) as cm:
            topo_order(doc)
        msg = str(cm.exception)
        self.assertIn("f-a", msg)
        self.assertIn("f-b", msg)

    def test_topo_order_self_reference_is_a_cycle(self):
        doc = Document(name="lazo")
        doc.add_feature(Feature(type="box", id="f-a", inputs=[make_ref("f-a", "face-0")]))
        with self.assertRaises(CycleError) as cm:
            topo_order(doc)
        self.assertIn("f-a", str(cm.exception))

    def test_topo_order_ignores_ref_to_missing_feature(self):
        doc = Document(name="rota")
        a = Feature(type="box", id="f-a")
        b = Feature(type="fillet", id="f-b", inputs=[make_ref("f-a", "face-0"), make_ref("fantasma", "face-9")])
        doc.add_feature(a)
        doc.add_feature(b)
        self.assertEqual(topo_order(doc), ["f-a", "f-b"])


class RecomputeTest(unittest.TestCase):
    def test_recompute_applies_chain_in_order_and_returns_results(self):
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        report = recompute(doc, kernel, impls=impls)
        self.assertIsInstance(report, dict)
        self.assertEqual(set(report), {a.id, b.id, c.id})
        self.assertEqual(report.applied, [a.id, b.id, c.id])
        self.assertEqual(report.broken_refs, [])
        self.assertEqual(report.skipped, [])
        for fid in (a.id, b.id, c.id):
            self.assertIsInstance(report[fid], Result)
            self.assertEqual(report[fid].feature_id, fid)
        self.assertEqual(
            report[c.id].shape,
            ("boolean", (("box", 254.0, 25.4), ("fillet", ("box", 254.0, 25.4), 2.0)), 1.0),
        )
        self.assertEqual(rec.applied, [a.id, b.id, c.id])

    def test_recompute_does_not_reapply_clean_features(self):
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        first = recompute(doc, kernel, impls=impls)
        rec.applied.clear()
        second = recompute(doc, kernel, impls=impls)
        self.assertEqual(rec.applied, [])
        self.assertEqual(second.applied, [])
        self.assertEqual(set(second), {a.id, b.id, c.id})
        for fid in (a.id, b.id, c.id):
            self.assertIs(second[fid], first[fid])

    def test_changing_parameter_of_a_reapplies_three_features(self):
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        recompute(doc, kernel, impls=impls)
        rec.applied.clear()
        doc.parameters["L"] = 300.0
        report = recompute(doc, kernel, impls=impls)
        self.assertEqual(rec.applied, [a.id, b.id, c.id])
        self.assertEqual(report.applied, [a.id, b.id, c.id])
        self.assertEqual(report[a.id].shape, ("box", 300.0, 25.4))

    def test_changing_parameter_of_c_reapplies_one_feature(self):
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        first = recompute(doc, kernel, impls=impls)
        rec.applied.clear()
        doc.parameters["K"] = 2.0
        report = recompute(doc, kernel, impls=impls)
        self.assertEqual(rec.applied, [c.id])
        self.assertEqual(report.applied, [c.id])
        self.assertIs(report[a.id], first[a.id])
        self.assertIs(report[b.id], first[b.id])
        self.assertEqual(report[c.id].shape[2], 2.0)

    def test_feature_params_are_evaluated_against_document_parameters(self):
        kernel = object()
        rec = _Recorder()
        doc = Document(name="eval", parameters={"L": 254.0, "H": 25.4})
        a = Feature(type="box", params={"L": "L/2", "H": "H*2"})
        doc.add_feature(a)
        report = recompute(doc, kernel, impls={"box": _BoxImpl(rec)})
        self.assertEqual(report[a.id].shape, ("box", 127.0, 50.8))

    def test_apply_context_exposes_doc_kernel_inputs_and_params(self):
        seen = {}

        class _ProbeImpl(object):
            type = "boolean"

            def apply(self, ctx):
                seen["ctx"] = ctx
                seen["doc"] = ctx.doc
                seen["kernel"] = ctx.kernel
                seen["params"] = dict(ctx.params)
                seen["input_shapes"] = dict(ctx.input_shapes)
                seen["refs"] = list(ctx.refs)
                return Result(shape="probe", feature_id=ctx.feature.id, type=self.type)

        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        impls["boolean"] = _ProbeImpl()
        recompute(doc, kernel, impls=impls)
        self.assertIs(seen["doc"], doc)
        self.assertIs(seen["kernel"], kernel)
        self.assertEqual(seen["params"], {"grow": 1.0})
        self.assertEqual(set(seen["input_shapes"]), {a.id, b.id})
        self.assertEqual(seen["input_shapes"][a.id], ("box", 254.0, 25.4))
        self.assertEqual(seen["input_shapes"][b.id], ("fillet", ("box", 254.0, 25.4), 2.0))
        self.assertEqual([r.feature_id for r in seen["refs"]], [a.id, b.id])
        self.assertEqual([r.topo_id for r in seen["refs"]], ["face-0", "edge-1"])
        self.assertIsInstance(seen["ctx"], ApplyContext)
        self.assertIs(seen["ctx"].feature, c)

    def test_missing_feature_impl_raises_hk3d_error(self):
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        # Un tipo que no está en `impls` ni en el registro global: desde M3 el
        # registro global trae los 9 tipos (box, fillet, boolean, extrude, ...),
        # así que "falta el impl" se prueba con un tipo inexistente.
        c.type = "tipo-no-registrado"
        with self.assertRaises(Hk3dError) as cm:
            recompute(doc, kernel, impls=impls)
        self.assertIn("tipo-no-registrado", str(cm.exception))

    def test_deleted_producer_is_reported_as_broken_ref(self):
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        recompute(doc, kernel, impls=impls)
        doc.remove_feature(b.id)
        rec.applied.clear()
        report = recompute(doc, kernel, impls=impls, raise_broken=False)
        self.assertEqual(rec.applied, [])
        self.assertEqual(set(report), {a.id})
        self.assertEqual(len(report.broken_refs), 1)
        entry = report.broken_refs[0]
        self.assertEqual(entry["feature_id"], b.id)
        self.assertEqual(entry["topo_id"], "edge-1")
        self.assertEqual(entry["kind"], "edge")
        self.assertEqual(report.skipped, [c.id])

    def test_broken_ref_raises_broken_reference_by_default(self):
        # S4: recompute lanza BrokenReference para la ref rota (por defecto).
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        doc.remove_feature(b.id)
        with self.assertRaises(BrokenReference) as cm:
            recompute(doc, kernel, impls=impls)
        exc = cm.exception
        self.assertEqual(exc.feature_id, b.id)
        self.assertEqual(exc.topo_id, "edge-1")
        self.assertIn(b.id, str(exc))
        self.assertIn("edge-1", str(exc))

    def test_default_impl_registry_is_used_when_impls_omitted(self):
        kernel = object()
        rec = _Recorder()
        doc = Document(name="registro", parameters={"L": 10.0, "H": 2.0})
        a = Feature(type="box", params={"L": "L", "H": "H"})
        doc.add_feature(a)
        register_impl(_BoxImpl(rec))
        self.addCleanup(unregister_impl, "box")
        report = recompute(doc, kernel)
        self.assertEqual(rec.applied, [a.id])
        self.assertEqual(report[a.id].shape, ("box", 10.0, 2.0))

    def test_explicit_cache_dict_is_honoured(self):
        kernel = object()
        rec = _Recorder()
        doc, a, b, c, impls = build_chain(rec, kernel)
        cache = {}
        recompute(doc, kernel, impls=impls, cache=cache)
        rec.applied.clear()
        recompute(doc, kernel, impls=impls, cache=cache)
        self.assertEqual(rec.applied, [])
        self.assertIn("results", cache)


if __name__ == "__main__":
    unittest.main()
