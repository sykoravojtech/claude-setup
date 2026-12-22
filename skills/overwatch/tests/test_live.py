import json, os, pathlib, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import ow_live

FX = pathlib.Path(__file__).resolve().parent / "fixtures"


class ParseHc(unittest.TestCase):
    def test_parse_hc_event_fixture(self):
        t = ow_live.parse_hc_event((FX / "hc_event.json").read_text())
        self.assertEqual(len(t), 3)
        self.assertEqual(len(t["t1"]["records"]), 2)
        self.assertEqual(set(t["t1"]["records"][0]), {"id", "title", "state"})
        self.assertTrue(t["box/t2"]["claude"])
        self.assertEqual(t["box/t2"]["name"], "write-docs")
        self.assertFalse(t["t3"]["claude"])
        self.assertEqual(t["t1"]["state"], "live")
        self.assertIn("status_ms", t["t1"])

    def test_bad_line(self):
        self.assertEqual(ow_live.parse_hc_event("not json"), {})

    def test_claude_by_argv_only(self):
        line = json.dumps({"terminals": [{"address": "t1", "state": "live", "status": None,
                                          "foreground": {"argv": ["claude"]}}]})
        self.assertTrue(ow_live.parse_hc_event(line)["t1"]["claude"])


class Chat(unittest.TestCase):
    def test_read_chat_folds_tools(self):
        items = ow_live.read_chat(FX / "transcript.jsonl")
        self.assertEqual([i["kind"] for i in items], ["you", "claude", "tools", "claude"])
        tools = items[2]
        self.assertEqual(len(tools["calls"]), 2)
        self.assertTrue(tools["calls"][0]["input"].startswith("cd /home"))
        self.assertTrue(tools["calls"][0]["result"].startswith("4:import"))
        self.assertLessEqual(len(tools["calls"][0]["result"]), 80)
        self.assertEqual(items[0]["ts"], "2026-01-05T10:00:00.000Z")

    def test_limit_and_before(self):
        items = ow_live.read_chat(FX / "transcript.jsonl", limit=2)
        self.assertEqual([i["kind"] for i in items], ["tools", "claude"])
        older = ow_live.read_chat(FX / "transcript.jsonl", before=items[0]["ts"])
        self.assertEqual([i["kind"] for i in older], ["you", "claude"])

    def test_missing_file(self):
        self.assertEqual(ow_live.read_chat("/nonexistent/x.jsonl"), [])

    def test_transcript_path(self):
        p = ow_live.transcript_path("abc", "/Users/user/code")
        self.assertEqual(p.parent.name, "-Users-user-code")
        self.assertEqual(p.name, "abc.jsonl")
        self.assertEqual(ow_live.transcript_path("a", "/x/.claude/w").parent.name, "-x--claude-w")


class Ctx(unittest.TestCase):
    def test_read_ctx(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ow_live, "CTX_DIR", pathlib.Path(d)):
            (pathlib.Path(d) / "s1.json").write_text('{"effort": "medium", "ctx": 18}')
            self.assertEqual(ow_live.read_ctx("s1"), {"effort": "medium", "ctx": 18})
            self.assertIsNone(ow_live.read_ctx("nope"))


def fake_gh(out):
    return mock.patch.object(ow_live.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(out), ""))


def pr(state="OPEN", checks=(), merge="CLEAN"):
    return {"state": state, "title": "T", "mergeStateStatus": merge, "statusCheckRollup": list(checks)}


class Pr(unittest.TestCase):
    def test_pr_color_rules(self):
        ok = {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}
        bad = {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "FAILURE"}
        pend = {"__typename": "CheckRun", "status": "IN_PROGRESS", "conclusion": ""}
        ctx_err = {"__typename": "StatusContext", "state": "ERROR"}
        ctx_pend = {"__typename": "StatusContext", "state": "PENDING"}
        cases = [
            (pr("MERGED", [bad]), "merged"),
            (pr(checks=[ok, bad, pend]), "red"),
            (pr(checks=[ctx_err]), "red"),
            (pr(checks=[ok, pend]), "yellow"),
            (pr(checks=[ctx_pend]), "yellow"),
            (pr(checks=[ok], merge="BEHIND"), "yellow"),
            (pr(checks=[ok]), "green"),
            (pr("CLOSED", [ok]), "closed"),
            (pr(checks=[{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "CANCELLED"}]), "red"),
            (pr(checks=[ok], merge="DIRTY"), "red"),
        ]
        for data, color in cases:
            with fake_gh(data):
                self.assertEqual(ow_live.pr_status("u"), {"color": color, "title": "T"}, data)

    def test_gh_fails(self):
        with mock.patch.object(ow_live.subprocess, "run", side_effect=OSError):
            self.assertIsNone(ow_live.pr_status("u"))


def wait_for(cond, t=2.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.hits = []
        self.w = ow_live.Watcher(self.hits.append)
        self.w.start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.w.stop)

    def test_watcher_fires(self):
        f = self.dir / "a.json"
        f.write_text("1")
        self.w.add(f)
        time.sleep(0.1)
        t0 = time.time()
        f.write_text("2")
        self.assertTrue(wait_for(lambda: str(f) in self.hits, 1.0))
        self.assertLess(time.time() - t0, 1.0)

    def test_atomic_replace_keeps_watching(self):
        f = self.dir / "a.json"
        f.write_text("1")
        self.w.add(f)
        time.sleep(0.1)
        for n in range(2):
            tmp = self.dir / "a.tmp"
            tmp.write_text(str(n))
            os.replace(tmp, f)
            self.assertTrue(wait_for(lambda: len(self.hits) > n), n)
            time.sleep(0.1)
        self.hits.clear()
        f.write_text("again")  # a write to the new inode still fires
        self.assertTrue(wait_for(lambda: str(f) in self.hits, 1.0))

    def test_directory_new_file(self):
        self.w.add(self.dir)
        time.sleep(0.1)
        (self.dir / "new.json").write_text("x")
        self.assertTrue(wait_for(lambda: str(self.dir) in self.hits, 1.0))

    def test_add_after_start_and_remove(self):
        f = self.dir / "b.json"
        f.write_text("1")
        self.w.add(f)
        self.w.remove(f)
        time.sleep(0.1)
        f.write_text("2")
        time.sleep(0.8)
        self.assertEqual(self.hits, [])


def snap(*addrs, msg="m"):
    return json.dumps({"seq": 1, "terminals": [
        {"address": a, "state": "live", "title": "t", "labels": {}, "status_ms": 1,
         "status": {"app": "claude-code", "state": "idle", "msg": msg}} for a in addrs]})


HB = '{"jsonrpc":"2.0","method":"heartbeat","params":{"seq":2}}'


def notif(typ, term, data):
    return json.dumps({"jsonrpc": "2.0", "method": "event",
                       "params": {"terminal": term, "type": typ, "seq": 3, "data": data}})


def feed(lines, snap_cmd=None):
    """Run HcEvents over fixed lines; return every on_change map."""
    got = []
    script = "".join("printf '%s\\n' '" + ln + "'; " for ln in lines) + "sleep 60"
    h = ow_live.HcEvents(got.append, cmd=["sh", "-c", script], snap_cmd=snap_cmd, restart_delay=0.2)
    h.start()
    time.sleep(0.8)
    h.stop()
    h.join(3)
    return got


class HcNotifications(unittest.TestCase):
    def test_heartbeat_keeps_terminals_and_is_silent(self):
        got = feed([snap("t1", "t2"), HB, HB])
        self.assertEqual(len(got), 1)
        self.assertEqual(set(got[0]), {"t1", "t2"})

    def test_status_event_merges(self):
        ev = notif("status", "t1", {"records": {}, "reported": True,
                                    "status": {"app": "claude-code", "msg": "new", "state": "working"}})
        got = feed([snap("t1", "t2"), ev])
        last = got[-1]
        self.assertEqual((last["t1"]["status"], last["t1"]["msg"]), ("working", "new"))
        self.assertEqual(last["t2"]["msg"], "m")
        self.assertEqual(last["t1"]["title"], "t")

    def test_created_event_refreshes(self):
        sc = ["sh", "-c", "printf '%s\\n' '" + snap("t1", "t2", "t3") + "'; sleep 60"]
        got = feed([snap("t1"), notif("created", "t3", {})], snap_cmd=sc)
        self.assertEqual(set(got[-1]), {"t1", "t2", "t3"})

    def test_failed_refresh_keeps_map(self):
        got = feed([snap("t1", "t2"), notif("lost", "t1", {})], snap_cmd=["false"])
        self.assertEqual(set(got[-1]), {"t1", "t2"})

    def test_unknown_terminal_refreshes(self):
        sc = ["sh", "-c", "printf '%s\\n' '" + snap("t1", "t9") + "'; sleep 60"]
        got = feed([snap("t1"), notif("status", "t9", {"status": {"state": "idle"}})], snap_cmd=sc)
        self.assertIn("t9", got[-1])


class HcEventsTest(unittest.TestCase):
    def test_streams_and_restarts(self):
        got = []
        line = (FX / "hc_event.json").read_text().strip()
        cmd = ["sh", "-c", "printf '%s\\n' '" + line + "'"]
        h = ow_live.HcEvents(got.append, cmd=cmd, restart_delay=0.2)
        h.start()
        self.assertTrue(wait_for(lambda: len(got) >= 2, 3.0))  # 2nd line means a restart happened
        h.stop()
        h.join(2)
        self.assertFalse(h.is_alive())
        self.assertIn("t1", got[0])

    def test_stop_ends_long_process(self):
        h = ow_live.HcEvents(lambda t: None, cmd=["sleep", "60"], restart_delay=0.2)
        h.start()
        time.sleep(0.3)
        t0 = time.time()
        h.stop()
        h.join(3)
        self.assertFalse(h.is_alive())
        self.assertLess(time.time() - t0, 3)

    def test_stop_before_start_spawns_nothing(self):
        h = ow_live.HcEvents(lambda t: None, cmd=["sleep", "60"])
        h.stop()
        h.start()
        h.join(2)
        self.assertFalse(h.is_alive())
        self.assertIsNone(h._proc)


if __name__ == "__main__":
    unittest.main()
