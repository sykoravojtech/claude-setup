import copy, json, os, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
import ow_state


def q(qid, asked, status="open"):
    return {"id": qid, "kind": "decision", "asked": asked, "text": "t", "options": [],
            "recommended": None, "why": "", "status": status, "answer": None,
            "answered_by": None, "answered_at": None, "confirmed": None, "thread": []}


def sess(name, questions, steps=(), status="needs-user"):
    return {"v": 1, "name": name, "role": "follower", "status": status,
            "plan": [{"step": s, "done": d} for s, d in steps],
            "questions": questions, "log": ["10:00 a"]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"OW_ROOT": self.tmp.name})
        p.start()
        self.addCleanup(p.stop)
        self.root = Path(self.tmp.name)
        (self.root / "sessions").mkdir()

    def put(self, data):
        (self.root / "sessions" / (data["name"] + ".json")).write_text(json.dumps(data, indent=2))


CTX = ["THE WORK: a", "WHY YOU: b", "AFTER: c"]


class TestContextGaps(unittest.TestCase):
    def q(self, **kw):
        return {**q("q1", "2026-11-24T10:00:00Z"), "context": CTX, **kw}

    def test_complete_questions_have_no_gaps(self):
        self.assertEqual(ow_state.context_gaps(self.q(options=["A", "B"], option_notes=["x", "y"])), [])
        self.assertEqual(ow_state.context_gaps(self.q(kind="pick", items=[{"id": "L1", "text": "t", "note": "n"}])), [])

    def test_context_needs_three_lines(self):
        self.assertEqual(ow_state.context_gaps(self.q(context=CTX[:2])), ["context"])
        self.assertEqual(ow_state.context_gaps(self.q(context=["a", "", "  "])), ["context"])
        self.assertEqual(ow_state.context_gaps(self.q(context=None)), ["context"])

    def test_option_notes(self):
        self.assertEqual(ow_state.context_gaps(self.q(options=["A", "B"])), ["option notes"])
        self.assertEqual(ow_state.context_gaps(self.q(options=["A", "B"], option_notes=["x"])), ["option notes"])
        self.assertEqual(ow_state.context_gaps(self.q(context=[], options=["A"], option_notes=[""])),
                         ["context", "option notes"])

    def test_item_notes(self):
        items = [{"id": "L1", "text": "t", "note": "n"}, {"id": "L2", "text": "t"}]
        self.assertEqual(ow_state.context_gaps(self.q(kind="pick", items=items)), ["item notes"])

    def test_action_and_review_need_only_context(self):
        for kind in ("action", "review"):
            self.assertEqual(ow_state.context_gaps(self.q(kind=kind, options=["A"])), [])
            self.assertEqual(ow_state.context_gaps(self.q(kind=kind, context=[])), ["context"])

    def test_answered_question_has_no_gaps(self):
        for st in ("answered-by-user", "answered-by-overwatch"):
            self.assertEqual(ow_state.context_gaps(self.q(status=st, context=[], options=["A"])), [])


class TestState(Base):
    def test_template_parses(self):
        t = json.loads((SKILL / "template.json").read_text())
        for k in "v name hc claude_session role goal status plan catch_up links questions log waiting_since waiting_for".split():
            self.assertIn(k, t)

    def test_bad_waiting_fields_warn(self):
        for k, v in (("waiting_since", "soon"), ("waiting_for", 5)):
            self.put({"name": "w", k: v})
            w = [x for x in ow_state.load_all() if x["name"] == "w"][0]["_warnings"]
            self.assertTrue(any(x.startswith(k) for x in w), (k, w))
        self.put({"name": "w", "waiting_since": None, "waiting_for": None})
        self.assertEqual(ow_state.load_all()[0]["_warnings"], [])

    def test_root_follows_env(self):
        self.assertEqual(ow_state.ROOT, self.root)

    def test_file_stem_is_the_identity(self):
        (self.root / "sessions" / "new.json").write_text(json.dumps(sess("old", [])))
        out = ow_state.load_all()
        self.assertEqual(out[0]["name"], "new")
        self.assertIn("name: old != file new", out[0]["_warnings"])

    def test_write_answer_thread_entry_in_one_write(self):
        (self.root / "sessions" / "a.json").write_text(json.dumps(sess("a", [q("q1", "2026-11-24T10:00:00Z")])))
        ow_state.write_answer("a", "q1", {"answer": "x"}, {"by": "overwatch"})
        d = json.loads((self.root / "sessions" / "a.json").read_text())["questions"][0]
        self.assertEqual((d["answer"], d["thread"]), ("x", [{"by": "overwatch"}]))

    def test_broken_file_is_listed(self):
        (self.root / "sessions" / "bad.json").write_text('{"name":')
        out = ow_state.load_all()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "bad")
        self.assertIsNotNone(out[0]["_error"])

    def test_bad_enum_warns(self):
        d = sess("a", [])
        d["status"] = "sleeping"
        self.put(d)
        self.assertEqual(ow_state.load_all()[0]["_warnings"], ["status: sleeping"])

    def test_question_enum_warns(self):
        x = q("q1", "2026-11-24T10:00:00Z")
        x["kind"] = "foo"
        self.put(sess("a", [x]))
        self.assertEqual(ow_state.load_all()[0]["_warnings"], ["q1.kind: foo"])

    def test_context_option_notes_attachments_warn(self):
        x = q("q1", "2026-11-24T10:00:00Z")
        x["options"] = ["A", "B"]
        x.update(context=["ok"], option_notes=["n1", "n2"], attachments=[{"kind": "image", "path": "/x.png"}])
        self.put(sess("a", [x]))
        self.assertEqual(ow_state.load_all()[0]["_warnings"], [])
        x.update(context="text", option_notes=["n1"], attachments=[{"kind": "movie"}, 5])
        self.put(sess("a", [x]))
        self.assertEqual(ow_state.load_all()[0]["_warnings"],
                         ["q1.context: not a list of strings", "q1.option_notes: not a list of strings matching options",
                          "q1.attachments: not a list of objects with a valid kind"])
        x.update(context=[1], option_notes=5, attachments="x")
        self.put(sess("a", [x]))
        self.assertEqual(len(ow_state.load_all()[0]["_warnings"]), 3)

    def test_unhashable_attachment_kind_warns_not_breaks(self):
        x = q("q1", "2026-11-24T10:00:00Z")
        for kind in (["image"], {"k": 1}):
            x["attachments"] = [{"kind": kind, "path": "/tmp/a.png"}]
            self.put(sess("a", [x]))
            s = ow_state.load_all()[0]
            self.assertIsNone(s.get("_error"))
            self.assertEqual(s["_warnings"], ["q1.attachments: not a list of objects with a valid kind"])

    def test_relative_attachment_path_warns(self):
        x = q("q1", "2026-11-24T10:00:00Z")
        x["attachments"] = [{"kind": "image", "path": "shots/a.png"}]
        self.put(sess("a", [x]))
        self.assertEqual(ow_state.load_all()[0]["_warnings"], ["q1.attachments: path must be absolute"])

    def test_pick_items_warn(self):
        x = q("q1", "2026-11-24T10:00:00Z")
        x["kind"] = "pick"
        x["items"] = [{"id": "L1", "text": "a"}, {"id": "L2", "text": "b", "group": "G"}]
        self.put(sess("a", [x]))
        self.assertEqual(ow_state.load_all()[0]["_warnings"], [])
        for bad, msg in (({}, "items: a pick"), ({"items": [{"id": "L1"}]}, "items: a pick"),
                         ({"items": [{"id": "L1", "text": "a"}, {"id": "L1", "text": "b"}]}, "items: ids repeat")):
            y = dict(x)
            y.pop("items")
            y.update(bad)
            self.put(sess("a", [y]))
            self.assertTrue(ow_state.load_all()[0]["_warnings"][0].startswith("q1." + msg), bad)

    def test_rank_oldest_first(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:20:00Z"), q("q2", "2026-11-24T10:00:00Z"),
                            q("q3", "2026-11-24T09:00:00Z", "answered-by-user")]))
        self.put(sess("d", [q("q1", "2026-11-24T08:00:00Z")], status="done"))
        r = ow_state.rank(ow_state.load_all(), datetime.now(timezone.utc))
        self.assertEqual(r, [("a", "q2"), ("a", "q1")])

    def test_rank_mixes_naive_and_z_timestamps(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:20:00"), q("q2", "2026-11-24T10:00:00Z")]))
        r = ow_state.rank(ow_state.load_all(), datetime.now(timezone.utc))
        self.assertEqual(r, [("a", "q2"), ("a", "q1")])

    def test_rank_tie_more_steps_first(self):
        t = "2026-11-24T10:00:00Z"
        self.put(sess("few", [q("q1", t)], [("x", True), ("y", False)]))
        self.put(sess("many", [q("q1", t)], [("x", False), ("y", False), ("z", False)]))
        r = ow_state.rank(ow_state.load_all(), datetime.now(timezone.utc))
        self.assertEqual(r, [("many", "q1"), ("few", "q1")])

    def test_write_answer_keeps_other_fields(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:00:00Z"), q("q2", "2026-11-24T10:10:00Z")],
                      [("s", False)]))
        before = json.loads((self.root / "sessions/a.json").read_text())
        got = ow_state.write_answer("a", "q1", {"status": "answered-by-user", "answer": "yes",
                                                "delivery": "saved"})
        after = json.loads((self.root / "sessions/a.json").read_text())
        self.assertEqual(got["answer"], "yes")
        self.assertEqual(after["questions"][0]["delivery"], "saved")
        for k in ("plan", "log"):
            self.assertEqual(json.dumps(before[k]), json.dumps(after[k]))
        self.assertEqual(json.dumps(before["questions"][1]), json.dumps(after["questions"][1]))

    def test_write_answer_rejects_other_keys(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:00:00Z")]))
        with self.assertRaises(ValueError):
            ow_state.write_answer("a", "q1", {"text": "x"})

    def test_missing_question_is_keyerror(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:00:00Z")]))
        with self.assertRaises(KeyError):
            ow_state.write_answer("a", "q9", {"answer": "x"})

    def test_append_thread(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:00:00Z")]))
        ow_state.append_thread("a", "q1", {"who": "user", "text": "hi"})
        d = json.loads((self.root / "sessions/a.json").read_text())
        self.assertEqual(d["questions"][0]["thread"], [{"who": "user", "text": "hi"}])

    def _racer(self):
        # Another writer appends to log right after our temp file is written.
        real = ow_state._write_tmp
        path = self.root / "sessions/a.json"
        state = {"n": 0}

        def racing(p, text):
            real(p, text)
            if state["n"] == 0:
                state["n"] = 1
                d = json.loads(path.read_text())
                d["log"].append("10:05 other writer")
                path.write_text(json.dumps(d))
                st = path.stat()
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        return racing

    def test_concurrent_session_edit_survives(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:00:00Z")]))
        with mock.patch.object(ow_state, "_write_tmp", self._racer()):
            ow_state.write_answer("a", "q1", {"answer": "yes"})
        d = json.loads((self.root / "sessions/a.json").read_text())
        self.assertIn("10:05 other writer", d["log"])
        self.assertEqual(d["questions"][0]["answer"], "yes")

    def test_conflict_after_three_retries(self):
        self.put(sess("a", [q("q1", "2026-11-24T10:00:00Z")]))
        real = ow_state._write_tmp
        path = self.root / "sessions/a.json"

        def always(p, text):
            real(p, text)
            st = path.stat()
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        with mock.patch.object(ow_state, "_write_tmp", always):
            with self.assertRaises(ow_state.Conflict):
                ow_state.write_answer("a", "q1", {"answer": "yes"})

    def test_malformed_structure_still_listed(self):
        a = sess("a", ["x"])
        a["plan"] = [1]
        noid = sess("b", [q("q1", "2026-11-24T10:00:00Z")])
        del noid["questions"][0]["id"]
        self.put(a)
        self.put(noid)
        self.put(sess("ok", [q("q1", "2026-11-24T10:00:00Z")]))
        out = {s["name"]: s for s in ow_state.load_all()}
        self.assertEqual(set(out), {"a", "b", "ok"})
        self.assertIn("questions[0]: not an object", out["a"]["_warnings"])
        self.assertIn("questions[0].id: missing or not a string", out["b"]["_warnings"])
        self.assertEqual(ow_state.rank(list(out.values()), datetime.now(timezone.utc)), [("ok", "q1")])

    def test_unhashable_and_nameless_do_not_crash(self):
        a = sess("a", [q("q1", "2026-11-24T10:00:00Z")])
        a["status"] = ["a"]
        b = sess("b", [q("q1", "2026-11-24T10:00:00Z")])
        b["questions"][0]["id"] = ["q"]
        b["questions"][0]["kind"] = {"x": 1}
        c = sess("c", [q("q1", "2026-11-24T10:00:00Z")])
        del c["name"]
        (self.root / "sessions" / "a.json").write_text(json.dumps(a))
        (self.root / "sessions" / "b.json").write_text(json.dumps(b))
        (self.root / "sessions" / "c.json").write_text(json.dumps(c))
        out = {s["name"]: s for s in ow_state.load_all()}
        self.assertEqual(set(out), {"a", "b", "c"})
        self.assertIn("status: ['a']", out["a"]["_warnings"])
        self.assertIn("name: missing or not a string", out["c"]["_warnings"])
        r = ow_state.rank(list(out.values()), datetime.now(timezone.utc))
        self.assertEqual(sorted(r), [("a", "q1"), ("c", "q1")])

    def test_write_on_broken_or_missing_file_is_valueerror(self):
        (self.root / "sessions" / "bad.json").write_text("{")
        for n in ("bad", "nope"):
            with self.assertRaises(ValueError):
                ow_state.write_answer(n, "q1", {"answer": "x"})

    def test_archive_moves_file(self):
        self.put(sess("a", []))
        p = ow_state.archive("a")
        self.assertEqual(p, self.root / "archive/a.json")
        self.assertTrue(p.exists())
        self.assertFalse((self.root / "sessions/a.json").exists())

    def test_log_event_appends_json_line(self):
        ow_state.log_event("click", name="a")
        ow_state.log_event("answer", name="b")
        lines = (self.root / "events.log").read_text().splitlines()
        self.assertEqual(json.loads(lines[0])["kind"], "click")
        self.assertEqual(json.loads(lines[1])["name"], "b")


class TestFileNames(unittest.TestCase):
    def test_new_file_name_id_label_and_archive_collision(self):
        tmp, o = tempfile.TemporaryDirectory(), ow_state
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, OW_ROOT=tmp.name)
        env.start(), self.addCleanup(env.stop)
        tmp_path = Path(tmp.name)
        (tmp_path / "sessions").mkdir()
        (tmp_path / "sessions" / "docs-a3f9c2.json").write_text(json.dumps({"name": "docs", "id": "a3f9c2"}))
        (tmp_path / "sessions" / "old.json").write_text(json.dumps({"name": "old"}))
        s = {x["name"]: x for x in o.load_all()}
        assert s["docs-a3f9c2"]["label"] == "docs" and s["docs-a3f9c2"]["id"] == "a3f9c2" and not s["docs-a3f9c2"]["_warnings"]
        assert s["old"]["label"] == "old" and len(s["old"]["id"]) == 6
        assert o.load_all()[0]["id"] == s[o.load_all()[0]["name"]]["id"]  # derived id is stable
        # archive keeps the file name; a collision keeps both files
        assert o.archive("docs-a3f9c2").name == "docs-a3f9c2.json"
        (tmp_path / "sessions" / "old.json").write_text(json.dumps({"name": "old"}))
        a1 = o.archive("old")
        (tmp_path / "sessions" / "old.json").write_text(json.dumps({"name": "old"}))
        a2 = o.archive("old")
        assert a1.name == "old.json" and a2.name != "old.json" and a2.exists() and a1.exists()


if __name__ == "__main__":
    unittest.main()
