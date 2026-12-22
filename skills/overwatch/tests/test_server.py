import json, os, signal, socket, subprocess, sys, tempfile, time, unittest, http.client
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
TESTS = SKILL / "tests"
BOARD = SKILL / "scripts" / "board.py"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def term(addr, state="live", status="idle"):
    return {"address": addr, "state": state, "title": "t", "labels": {}, "status_ms": 1,
            "status": {"app": "claude-code", "state": status, "msg": "m"}}


def ev(*terms):
    return json.dumps({"terminals": list(terms)})


def question(qid="q1", status="open", asked="2026-11-24T10:00:00Z"):
    return {"id": qid, "kind": "decision", "asked": asked, "text": "t", "options": ["Yes", "No"],
            "recommended": 0, "why": "", "status": status, "answer": None, "answered_by": None,
            "answered_at": None, "confirmed": None, "thread": []}


def session(name, hc, questions=(), role="follower"):
    return {"v": 1, "name": name, "hc": hc, "role": role, "status": "needs-user",
            "plan": [], "questions": list(questions), "links": [], "log": ["a"]}


class Sse:
    def __init__(self, port, path="/stream"):
        self.c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.c.request("GET", path)
        self.r = self.c.getresponse()

    def next(self):
        name = data = None
        while True:
            line = self.r.readline().decode()
            if not line:
                raise EOFError
            line = line.rstrip("\n")
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
            elif line == "" and name:
                return name, data

    def close(self):
        self.c.close()


class ServerCase(unittest.TestCase):
    events = ""
    exit_hc = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "root"
        (self.root / "sessions").mkdir(parents=True)
        self.log = Path(self.tmp.name) / "hc.log"
        self.evfile = Path(self.tmp.name) / "events.jsonl"
        self.port = free_port()
        self.clients = []
        self.bin = Path(self.tmp.name) / "bin"  # holds `hc` -> fake_hc, so real hc never runs
        self.bin.mkdir()
        (self.bin / "hc").symlink_to(TESTS / "fake_hc")

    def start(self):
        env = dict(os.environ, OW_ROOT=str(self.root), OW_PORT=str(self.port),
                   OW_CTX_DIR=str(Path(self.tmp.name) / "ctx"), FAKE_HC_LOG=str(self.log),
                   FAKE_HC_EVENTS=self.events, FAKE_HC_EVENTS_FILE=str(self.evfile),
                   PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        if self.exit_hc:
            env["FAKE_HC_EXIT"] = "1"
        self.proc = subprocess.Popen([sys.executable, str(BOARD), "serve"], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.1).close()
                break
            except OSError:
                time.sleep(0.05)
        else:
            self.fail("server did not start")
        # wait only when a live terminal will show up in the snapshot
        live = [t for t in json.loads(self.events or '{"terminals": []}')["terminals"] if t["state"] == "live"]
        if live and not self.exit_hc:
            self.wait_for(self.events_arrived, 5)  # the hc reader has delivered its terminals

    def events_arrived(self):
        s = Sse(self.port)
        try:
            d = s.next()[1]
        finally:
            s.close()
        return d["not_followed"] or any(x["live"]["status"] for x in d["sessions"])

    def stop(self):
        for c in self.clients:
            c.close()
        self.proc.send_signal(signal.SIGTERM)
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()

    def put(self, data):
        (self.root / "sessions" / (data["name"] + ".json")).write_text(json.dumps(data))

    def emit(self, *terms):
        with open(self.evfile, "a") as f:
            f.write(ev(*terms) + "\n")

    def sse(self, path="/stream"):
        s = Sse(self.port, path)
        self.clients.append(s)
        return s

    def raw(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body, headers or {})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        r = c.getresponse()
        out = json.loads(r.read())
        c.close()
        return out

    def hc_lines(self, cmd=None):
        try:
            rows = [json.loads(x) for x in self.log.read_text().splitlines()]
        except OSError:
            return []
        return [r for r in rows if cmd is None or r[:1] == [cmd]]

    def wait_for(self, fn, secs=5):
        end = time.time() + secs
        while time.time() < end:
            v = fn()
            if v:
                return v
            time.sleep(0.05)
        return fn()

    def wait_snapshot(self, s, pred, secs=5):
        end = time.time() + secs
        while time.time() < end:
            name, d = s.next()
            if name == "snapshot" and pred(d):
                return d
        self.fail("no matching snapshot")

    def qfile(self, name, qid="q1"):
        d = json.loads((self.root / "sessions" / f"{name}.json").read_text())
        return next(x for x in d["questions"] if x["id"] == qid)


class TestSnapshot(ServerCase):
    def test_snapshot_on_connect(self):
        self.events = ev(term("t1"), term("t2"), term("t9"))
        self.put(session("a", "t1", [question("q1", asked="2026-11-24T10:00:00Z")]))
        self.put(session("b", "t2", [question("q1", asked="2026-11-24T09:00:00Z")]))
        self.start()
        name, d = self.sse().next()
        self.assertEqual(name, "snapshot")
        self.assertEqual({s["name"] for s in d["sessions"]}, {"a", "b"})
        self.assertEqual(d["order"], [["b", "q1"], ["a", "q1"]])
        self.assertEqual([n["hc"] for n in d["not_followed"]], ["t9"])
        self.assertEqual([n["name"] for n in d["not_followed"]], ["t9"])  # title "t" is too short
        a = next(s for s in d["sessions"] if s["name"] == "a")
        self.assertEqual(a["live"]["status"], "idle")
        board = json.loads((self.root / "board.json").read_text())
        self.assertEqual(board["port"], self.port)
        self.assertIsNone(board["leader"])

    def test_snapshot_carries_context_gaps(self):
        full = {**question("q1"), "context": ["a", "b", "c"], "option_notes": ["x", "y"]}
        self.put(session("a", "t1", [full, question("q2"), question("q3", status="answered-by-user")]))
        self.start()
        qs = {x["id"]: x for x in self.sse().next()[1]["sessions"][0]["questions"]}
        self.assertEqual(qs["q1"]["_gaps"], [])
        self.assertEqual(qs["q2"]["_gaps"], ["context", "option notes"])
        self.assertEqual(qs["q3"]["_gaps"], [])

    def test_bad_file_and_leader(self):
        (self.root / "sessions" / "bad.json").write_text("{")
        self.put(session("boss", "t1", role="leader"))
        self.start()
        d = self.sse().next()[1]
        self.assertEqual(d["leader"]["name"], "boss")
        self.assertEqual([s["name"] for s in d["sessions"]], ["bad"])
        self.assertTrue(d["sessions"][0]["_error"])

    def test_file_edit_pushes_snapshot(self):
        s0 = session("a", "t1")
        self.put(s0)
        self.start()
        s = self.sse()
        s.next()
        time.sleep(0.3)
        s0["log"].append("new line")
        self.put(s0)
        d = self.wait_snapshot(s, lambda d: d["sessions"] and len(d["sessions"][0]["log"]) == 2)
        self.assertEqual(d["sessions"][0]["log"][-1], "new line")

    def test_events_reader_restarts(self):
        self.exit_hc = True
        self.start()
        self.assertTrue(self.wait_for(lambda: len(self.hc_lines("events")) >= 2, 6))


class TestAct(ServerCase):
    def setUp(self):
        super().setUp()
        self.events = ev(term("t1"))
        self.put(session("a", "t1", [question()]))

    def answer(self, **kw):
        return self.post("/act", dict({"op": "answer", "session": "a", "qid": "q1", "text": "Yes"}, **kw))

    def test_answer_sends_once(self):
        self.start()
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as ex:
            rs = list(ex.map(lambda _: self.answer(), range(2)))
        self.assertEqual(sorted(r["ok"] for r in rs), [False, True])
        sends = self.hc_lines("send")
        self.assertEqual(len(sends), 1)
        self.assertEqual(sends[0][-2:], ["t1", "[overwatch-board] q1: Yes"])
        q = self.qfile("a")
        self.assertEqual((q["status"], q["answered_by"], q["delivery"]), ("answered-by-user", "user", "delivered"))
        self.assertIn("answer", (self.root / "events.log").read_text())

    def test_answer_after_heartbeat(self):
        self.start()
        with open(self.evfile, "a") as f:
            f.write('{"jsonrpc":"2.0","method":"heartbeat","params":{"seq":2}}\n')
        time.sleep(0.5)
        self.assertEqual(self.answer()["delivery"], "delivered")
        self.assertEqual(len(self.hc_lines("send")), 1)

    def test_answer_by_option_index(self):
        self.start()
        r = self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "option": 1})
        self.assertEqual(r, {"ok": True, "delivery": "delivered"})
        self.assertEqual(self.qfile("a")["answer"], "No")

    def test_answer_to_finished_session(self):
        self.events = ev(term("t1", state="finished"))
        self.start()
        r = self.answer()
        self.assertEqual((r["ok"], r["delivery"]), (True, "not_delivered"))
        self.assertEqual(self.hc_lines("send"), [])
        self.assertEqual(self.qfile("a")["delivery"], "not_delivered")

    def test_answer_to_absent_terminal(self):
        self.events = ev(term("t7"))
        self.start()
        self.assertEqual(self.answer()["delivery"], "not_delivered")

    def test_answer_to_blocked_session_queues(self):
        self.events = ev(term("t1", status="blocked"))
        self.start()
        self.assertEqual(self.answer()["delivery"], "queued")
        self.assertEqual(self.hc_lines("send"), [])
        self.emit(term("t1", status="idle"))
        self.assertTrue(self.wait_for(lambda: len(self.hc_lines("send")) == 1))
        self.emit(term("t1", status="working"))
        time.sleep(0.5)
        self.assertEqual(len(self.hc_lines("send")), 1)
        self.assertEqual(self.wait_for(lambda: self.qfile("a").get("delivery") == "delivered"), True)

    def test_never_force(self):
        self.start()
        self.answer()
        self.assertNotIn("--force", self.hc_lines("send")[0])

    def test_confirm_and_override(self):
        self.put(session("a", "t1", [question(status="answered-by-overwatch")]))
        self.put(session("b", "t1", [question(status="answered-by-overwatch")]))
        self.put(session("boss", "t1", role="leader"))
        self.start()
        (self.root / "board.json").write_text(json.dumps({"port": self.port, "pid": 1,
                                                          "leader": {"name": "boss", "hc": "t1"}}))
        r = self.post("/act", {"op": "confirm", "session": "a", "qid": "q1"})
        self.assertEqual(r, {"ok": True, "delivery": "saved"})
        self.assertIs(self.qfile("a")["confirmed"], True)
        self.assertEqual(self.hc_lines("send"), [])
        r = self.post("/act", {"op": "override", "session": "b", "qid": "q1", "text": "No"})
        self.assertTrue(r["ok"])
        q = self.qfile("b")
        self.assertEqual((q["status"], q["answered_by"], q["answer"]), ("answered-by-user", "user", "No"))
        self.assertEqual(q["thread"][0]["by"], "overwatch")
        texts = [x[-1] for x in self.hc_lines("send")]
        self.assertIn("[overwatch-board] q1: No (overrides overwatch)", texts)
        self.assertIn("[overwatch-board] The user answered b q1: No", texts)
        # answer on a non-open question is refused
        self.assertFalse(self.post("/act", {"op": "answer", "session": "b", "qid": "q1", "text": "x"})["ok"])
        # confirm needs overwatch status
        self.assertFalse(self.post("/act", {"op": "confirm", "session": "b", "qid": "q1"})["ok"])

    def test_explain_ask_message(self):
        self.start()
        self.post("/act", {"op": "explain", "session": "a", "qid": "q1", "mode": "simpler"})
        self.post("/act", {"op": "ask", "session": "a", "qid": "q1", "text": "why?"})
        self.post("/act", {"op": "message", "session": "a", "text": "hello"})
        texts = [x[-1] for x in self.hc_lines("send")]
        self.assertEqual(texts, [
            '[overwatch-board] explain q1: simpler. Reply in the thread of q1 in your state file '
            '(kind "explain", mode "simpler", text, per_option).',
            "[overwatch-board] about q1: why?. Reply in the thread of q1 in your state file.",
            "hello"])
        th = self.qfile("a")["thread"]
        self.assertEqual([(t["by"], t["kind"]) for t in th], [("user", "explain"), ("user", "ask")])
        self.assertEqual(self.qfile("a")["status"], "open")

    def test_explain_context_mode(self):
        self.start()
        self.assertTrue(self.post("/act", {"op": "explain", "session": "a", "qid": "q1", "mode": "context"})["ok"])
        self.assertIn('explain q1: context. Reply', self.hc_lines("send")[-1][-1])
        self.assertTrue(self.hc_lines("send")[-1][-1].endswith(
            " Rewrite context of q1 as THE WORK, WHY YOU, AFTER, RISK, and one option_notes line per option. "
            "Explain every code name."))
        self.assertEqual(self.qfile("a")["thread"][-1]["mode"], "context")

    def test_wrong_types_refused_before_write(self):
        self.start()
        for body in ({"op": "answer", "session": "a", "qid": "q1", "text": 123},
                     {"op": "answer", "session": "a", "qid": "q1", "option": [1]},
                     {"op": "answer", "session": "a", "qid": ["q1"], "text": "x"},
                     {"op": "message", "session": "a", "text": {"x": 1}},
                     {"op": "explain", "session": "a", "qid": "q1", "mode": "nope"},
                     {"op": "answer", "session": 5, "qid": "q1", "text": "x"}):
            self.assertFalse(self.post("/act", body)["ok"], body)
        self.assertFalse(self.post("/open", {"session": 5})["ok"])
        self.assertEqual(self.qfile("a")["status"], "open")
        self.assertEqual(self.hc_lines("send"), [])

    def test_queued_mark_is_not_overwritten(self):
        self.events = ev(term("t1", status="blocked"))
        self.start()
        self.assertEqual(self.answer()["delivery"], "queued")
        self.assertEqual(self.qfile("a")["delivery"], "queued")
        self.emit(term("t1", status="idle"))
        self.assertTrue(self.wait_for(lambda: self.qfile("a").get("delivery") == "delivered"))
        time.sleep(0.3)
        self.assertEqual(self.qfile("a")["delivery"], "delivered")

    def test_errors_are_ok_false(self):
        self.start()
        for body in ({"op": "answer", "session": "a", "qid": "nope", "text": "x"},
                     {"op": "answer", "session": "missing", "qid": "q1", "text": "x"},
                     {"op": "answer", "session": "../a", "qid": "q1", "text": "x"},
                     {"op": "bogus", "session": "a"}):
            r = self.post("/act", body)
            self.assertFalse(r["ok"], body)
            self.assertTrue(r["error"])

    def test_message_to_not_followed_terminal(self):
        self.events = ev(term("t1"), term("box/t9"))
        self.start()
        r = self.post("/act", {"op": "message", "session": "box/t9", "text": "hi"})
        self.assertEqual(r, {"ok": True, "delivery": "delivered"})
        self.assertEqual(self.hc_lines("send")[0][-2:], ["box/t9", "hi"])
        self.assertFalse(self.post("/act", {"op": "answer", "session": "box/t9", "qid": "q1", "text": "x"})["ok"])
        self.assertFalse(self.post("/act", {"op": "message", "session": "../x", "text": "hi"})["ok"])
        self.assertEqual(len(self.hc_lines("send")), 1)

    def test_open_without_herdr_app_copies(self):
        self.start()
        r = self.post("/open", {"session": "a"})
        self.assertFalse(r["ok"])
        self.assertEqual(r["copy"], "hc attach t1")


class TestResend(ServerCase):
    def test_done_session_refuses_answers(self):
        self.events = ev(term("t1"))
        d = session("a", "t1", [question(), question("q2", status="answered-by-overwatch")])
        d["status"] = "done"
        self.put(d)
        self.start()
        r = self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "text": "Yes"})
        self.assertEqual(r, {"ok": False, "error": "session is done"})
        r = self.post("/act", {"op": "override", "session": "a", "qid": "q2", "text": "No"})
        self.assertEqual(r, {"ok": False, "error": "session is done"})
        self.assertEqual(self.hc_lines("send"), [])

    def test_resend_after_not_delivered(self):
        self.events = ev(term("t1"))
        q = question(status="answered-by-user")
        q.update(answer="Yes", delivery="not_delivered")
        self.put(session("a", "t1", [q]))
        self.start()
        r = self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "text": "Yes"})
        self.assertEqual(r, {"ok": True, "delivery": "delivered"})
        self.assertEqual(self.qfile("a")["delivery"], "delivered")
        self.assertFalse(self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "text": "x"})["ok"])

    def test_queued_answer_is_requeued_on_restart(self):
        self.events = ev(term("t1", status="blocked"))
        q = question(status="answered-by-user")
        q.update(answer="Yes", delivery="queued")
        self.put(session("a", "t1", [q]))
        self.start()
        self.assertEqual(self.hc_lines("send"), [])
        self.emit(term("t1", status="idle"))
        self.assertTrue(self.wait_for(lambda: len(self.hc_lines("send")) == 1))
        self.assertEqual(self.hc_lines("send")[0][-1], "[overwatch-board] q1: Yes")
        self.assertEqual(self.wait_for(lambda: self.qfile("a")["delivery"] == "delivered"), True)


class TestPick(ServerCase):
    def setUp(self):
        super().setUp()
        x = question()
        x.update(kind="pick", options=[], items=[
            {"id": "L1", "group": "Lessons", "text": "a"}, {"id": "E1", "group": "Tasks", "text": "b"},
            {"id": "L2", "group": "Lessons", "text": "c"}, {"id": "E2", "group": "Tasks", "text": "d"},
            {"id": "X", "text": "e"}])
        self.put(session("a", "t1", [x]))
        self.events = ev(term("t1"))
        self.start()

    def test_pick_answer_sends_once(self):
        r = self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "picks": ["E2", "L2", "L1", "X"]})
        self.assertTrue(r["ok"])
        want = "Lessons L1 L2; Tasks E2; Items X"
        self.assertEqual([x[-1] for x in self.hc_lines("send")], ["[overwatch-board] q1: " + want])
        self.assertEqual(self.qfile("a")["answer"], want)

    def test_pick_none(self):
        self.assertTrue(self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "picks": []})["ok"])
        self.assertEqual(self.qfile("a")["answer"], "none")

    def test_bad_items_send_nothing(self):
        for bad in ({"id": "L;1", "group": "G", "text": "t"}, {"id": "L1", "group": "G\nH", "text": "t"},
                    {"id": "L1", "group": "G"}, {"id": "L1", "group": "G;H", "text": "t"}):
            x = question()
            x.update(kind="pick", options=[], items=[bad, {"id": "Z", "text": "ok"}])
            self.put(session("a", "t1", [x]))
            r = self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "picks": ["Z"]})
            self.assertFalse(r["ok"], bad)
        self.assertEqual(self.hc_lines("send"), [])
        self.assertEqual(self.qfile("a")["status"], "open")

    def test_bad_picks_send_nothing(self):
        for picks in (["nope"], "L1", [1], None):
            self.assertFalse(self.post("/act", {"op": "answer", "session": "a", "qid": "q1", "picks": picks})["ok"], picks)
        self.assertEqual(self.hc_lines("send"), [])
        self.assertEqual(self.qfile("a")["status"], "open")


class TestAttachment(ServerCase):
    PNG = b"\x89PNG\r\n\x1a\n0000"

    def setUp(self):
        super().setUp()
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        (d / "a.png").write_bytes(self.PNG)
        (d / "n.txt").write_text("secret")
        x = question()
        x["attachments"] = [{"kind": "image", "path": str(d / "a.png")},
                            {"kind": "image", "path": str(d / "n.txt")},
                            {"kind": "image", "path": str(d / "gone.png")},
                            {"kind": "localhost", "url": "http://localhost:1/"},
                            "x", 5,
                            {"kind": "image", "path": os.path.relpath(d / "a.png")},  # exists, but relative
                            {"kind": "image", "path": str(d / "locked.png")}]
        (d / "locked.png").write_bytes(self.PNG)
        (d / "locked.png").chmod(0)
        self.addCleanup(lambda: (d / "locked.png").chmod(0o600))
        self.put(session("a", "t1", [x]))
        self.events = ev(term("t1"))
        self.start()

    def get(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, None, headers or {})
        r = c.getresponse()
        out = (r.status, r.getheader("Content-Type"), r.read())
        c.close()
        return out

    def test_served_when_listed(self):
        self.assertEqual(self.get("/attachment?session=a&qid=q1&i=0"), (200, "image/png", self.PNG))

    def test_404_cases(self):
        for q in ("session=a&qid=q1&i=1", "session=a&qid=q1&i=2", "session=a&qid=q1&i=3",
                  "session=a&qid=q1&i=9", "session=a&qid=q1&i=-1", "session=a&qid=q1&i=x",
                  "session=a&qid=q2&i=0", "session=..%2Fa&qid=q1&i=0", "session=nope&qid=q1&i=0",
                  "session=a&qid=q1&i=7&path=/etc/passwd"):
            self.assertEqual(self.get("/attachment?" + q)[0], 404, q)

    def test_non_dict_attachment_404(self):
        for i in (4, 5):
            self.assertEqual(self.get(f"/attachment?session=a&qid=q1&i={i}")[0], 404, i)
        self.assertEqual(self.get("/attachment?session=a&qid=q1&i=0")[0], 200)  # the server still answers

    def test_relative_path_404(self):
        self.assertEqual(self.get("/attachment?session=a&qid=q1&i=6")[0], 404)

    @unittest.skipIf(os.geteuid() == 0, "root can read a chmod 000 file")
    def test_unreadable_file_404(self):
        self.assertEqual(self.get("/attachment?session=a&qid=q1&i=7")[0], 404)
        self.assertEqual(self.get("/attachment?session=a&qid=q1&i=0")[0], 200)

    def test_nosniff_on_every_response(self):
        for path in ("/attachment?session=a&qid=q1&i=0", "/attachment?session=a&qid=q1&i=1", "/"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("GET", path)
            r = c.getresponse(); r.read(); c.close()
            self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff", path)

    def test_untrusted_host_403(self):
        self.assertEqual(self.get("/attachment?session=a&qid=q1&i=0", {"Host": "evil.example:%d" % self.port})[0], 403)


class TestFileLink(ServerCase):
    def setUp(self):
        super().setUp()
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        (d / "a.md").write_text("# hi")
        (d / "p.html").write_text("<b>x</b>")
        (d / "i.png").write_bytes(b"\x89PNG")
        (d / "b.bin").write_bytes(b"\0\1")
        (d / "sub").mkdir()
        (self.root / "briefs").mkdir()
        (self.root / "briefs" / "n.md").write_text("rel")
        s = session("a", "t1", [question()])
        s["links"] = [{"kind": "file", "path": str(d / "a.md")}, {"kind": "file", "path": str(d / "p.html")},
                      {"kind": "file", "path": str(d / "i.png")}, {"kind": "file", "path": str(d / "b.bin")},
                      {"kind": "file", "path": str(d / "gone.md")}, {"kind": "file", "path": str(d / "sub")},
                      {"kind": "pr", "url": "https://github.com/o/r/pull/1", "path": str(d / "a.md")},
                      {"kind": "file", "path": "briefs/n.md"}, {"kind": "file", "path": 5}, "x", {"kind": "file", "path": "~nobody-here/x"}]
        self.put(s)
        self.events = ev(term("t1"))
        self.start()

    get = TestAttachment.get

    def test_served_with_types(self):
        self.assertEqual(self.get("/file?session=a&i=0"), (200, "text/plain; charset=utf-8", b"# hi"))
        self.assertEqual(self.get("/file?session=a&i=1")[:2], (200, "text/html; charset=utf-8"))
        self.assertEqual(self.get("/file?session=a&i=2")[:2], (200, "image/png"))
        self.assertEqual(self.get("/file?session=a&i=3")[:2], (200, "application/octet-stream"))

    def test_relative_path_starts_at_the_state_root(self):
        self.assertEqual(self.get("/file?session=a&i=7"), (200, "text/plain; charset=utf-8", b"rel"))

    def test_html_is_sandboxed(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/file?session=a&i=1")
        r = c.getresponse(); r.read(); c.close()
        self.assertEqual(r.getheader("Content-Security-Policy"), "sandbox allow-scripts")

    def test_404_cases(self):
        for q in ("session=a&i=4", "session=a&i=5", "session=a&i=6", "session=a&i=8", "session=a&i=9",
                  "session=a&i=10", "session=a&i=11", "session=a&i=-1", "session=a&i=x", "session=a", "session=..%2Fa&i=0",
                  "session=nope&i=0", "session=a&i=4&path=/etc/passwd"):
            self.assertEqual(self.get("/file?" + q)[0], 404, q)

    def test_untrusted_host_403(self):
        self.assertEqual(self.get("/file?session=a&i=0", {"Host": "evil.example:%d" % self.port})[0], 403)


class TestTrust(ServerCase):
    def setUp(self):
        super().setUp()
        self.events = ev(term("t1"))
        self.put(session("a", "t1", [question()]))
        self.start()
        self.body = json.dumps({"op": "message", "session": "a", "text": "rm -rf"})

    def test_text_plain_post_is_refused(self):
        self.assertEqual(self.raw("POST", "/act", self.body, {"Content-Type": "text/plain"}), 403)
        self.assertEqual(self.hc_lines("send"), [])

    def test_evil_origin_post_is_refused(self):
        h = {"Content-Type": "application/json", "Origin": "https://evil.example"}
        self.assertEqual(self.raw("POST", "/act", self.body, h), 403)
        self.assertEqual(self.hc_lines("send"), [])

    def test_evil_host_is_refused(self):
        self.assertEqual(self.raw("GET", "/stream", None, {"Host": "evil.example:%d" % self.port}), 403)
        h = {"Content-Type": "application/json", "Host": "evil.example:%d" % self.port}
        self.assertEqual(self.raw("POST", "/act", self.body, h), 403)
        self.assertEqual(self.hc_lines("send"), [])

    def test_localhost_is_allowed(self):
        h = {"Content-Type": "application/json", "Host": "localhost:%d" % self.port,
             "Origin": "http://localhost:%d" % self.port}
        self.assertEqual(self.raw("POST", "/act", self.body, h), 200)
        self.assertEqual(self.raw("GET", "/", None, {"Host": "localhost:%d" % self.port}), 200)


class TestChatAndStatic(ServerCase):
    def test_chat_screen_for_not_followed(self):
        self.events = ev(term("t9"))
        self.start()
        s = self.sse("/chat/t9/stream")
        name, d = s.next()
        self.assertEqual(name, "chat")
        self.assertIn("SCREEN TEXT", d["text"])

    def test_chat_transcript(self):
        home = Path(self.tmp.name) / "proj"
        (home / "slug").mkdir(parents=True)
        (home / "slug" / "cs1.jsonl").write_text(json.dumps(
            {"type": "user", "timestamp": "2026-11-24T10:00:00Z", "message": {"content": "hi"}}) + "\n")
        s0 = session("a", "t1")
        s0["claude_session"] = "cs1"
        self.put(s0)
        self.events = ev(term("t1"))
        self.proj = home
        os.environ["OW_PROJECTS_DIR"] = str(home)
        self.addCleanup(os.environ.pop, "OW_PROJECTS_DIR", None)
        self.start()
        s = self.sse("/chat/a/stream")
        name, d = s.next()
        self.assertEqual(d["items"][0]["text"], "hi")
        with open(home / "slug" / "cs1.jsonl", "a") as f:
            f.write(json.dumps({"type": "assistant", "timestamp": "2026-11-24T10:01:00Z",
                                "message": {"content": [{"type": "text", "text": "yo"}]}}) + "\n")
        name, d = s.next()
        self.assertEqual([i["text"] for i in d["items"]], ["hi", "yo"])

    def test_root_page_and_assets(self):
        self.start()
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/")
        self.assertEqual(c.getresponse().status, 200)
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/assets/../scripts/board.py")
        self.assertEqual(c.getresponse().status, 404)
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/assets/a%00b")
        self.assertEqual(c.getresponse().status, 404)


class TestWait(ServerCase):
    def ago(self, minutes):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - minutes * 60))

    def test_wait_levels(self):
        t = lambda addr, st: dict(term(addr, status=st), status_ms=int((time.time() - 3 * 3600) * 1000))
        self.events = ev(term("t1"), term("t2"), term("t3"), term("t4"), t("t9", "blocked"))
        red = session("red", "t1")
        red["waiting_since"], red["waiting_for"] = self.ago(180), 'Type "yes 1 and 2"'
        self.put(red)
        self.put(session("amber", "t2", [question("q1", asked=self.ago(40))]))
        self.put(session("fresh", "t3", [question("q1", asked=self.ago(5))]))
        done = session("done", "t4")
        done["status"], done["waiting_since"] = "done", self.ago(500)
        self.put(done)
        self.start()
        d = self.sse().next()[1]
        w = {s["name"]: s["wait"] for s in d["sessions"]}
        self.assertEqual((w["red"]["level"], w["red"]["source"], w["red"]["for"]),
                         ("red", "waiting_since", 'Type "yes 1 and 2"'))
        self.assertEqual((w["amber"]["level"], w["amber"]["source"]), ("amber", "question"))
        self.assertEqual(w["amber"]["for"], "t \u2192 Yes")
        self.assertEqual(w["fresh"]["level"], "none")
        self.assertEqual((w["done"]["level"], w["done"]["since"]), ("none", None))
        nf = d["not_followed"][0]["wait"]
        self.assertEqual((nf["level"], nf["source"]), ("red", "dialog"))
        self.assertEqual(nf["for"], "Blocked on a dialog: open it in herdr")
        self.assertEqual([x[1] for x in d["waits"]], ["red", "red", "amber"])
        self.assertEqual({x[0] for x in d["waits"][:2]}, {"red", "t9"})


class TestCli(ServerCase):
    def test_status_and_archive(self):
        self.put(session("a", "t1", [question("q1", asked="2026-11-24T10:00:00Z")]))
        env = dict(os.environ, OW_ROOT=str(self.root))
        out = subprocess.run([sys.executable, str(BOARD), "status"], env=env, capture_output=True, text=True).stdout
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertIn("a q1", out)
        subprocess.run([sys.executable, str(BOARD), "archive", "a"], env=env, check=True)
        self.assertTrue((self.root / "archive" / "a.json").exists())


if __name__ == "__main__":
    unittest.main()
