"""Tests install.sh in a temporary home folder. Run: python3 tests/test_install.py"""
import json, os, pty, shutil, subprocess, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = sorted(p.parent.name for p in REPO.glob("skills/*/SKILL.md"))
PLUGIN = ".config/herdr/plugins/worktree-label"
APP = ".config/herdr-app"


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "my home"
        self.home.mkdir()
        self.dest = self.home / ".claude" / "skills"
        # A PATH without herdr: the tests decide whether Herdr is there.
        bin_ = Path(self.tmp.name) / "bin"
        bin_.mkdir()
        for tool in ("bash", "basename", "dirname", "readlink", "mkdir", "mktemp", "mv", "cp", "cmp", "ln", "python3", "git"):
            (bin_ / tool).symlink_to(shutil.which(tool))
        self.env = {"HOME": str(self.home), "PATH": str(bin_)}

    def run_it(self, *args):
        return subprocess.run([str(REPO / "install.sh"), *args], env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def run_tty(self, answer, *args):
        master, slave = pty.openpty()
        os.write(master, answer.encode() + b"\n")
        r = subprocess.run([str(REPO / "install.sh"), *args], env=self.env, stdin=slave, capture_output=True, text=True)
        os.close(master), os.close(slave)
        return r

    def put_own(self):
        own = self.dest / "away"
        own.mkdir(parents=True)
        (own / "SKILL.md").write_text("mine")
        return own / "SKILL.md"

    def test_clean_home_then_again(self):
        self.assertEqual(self.run_it().returncode, 0)
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), SKILLS)
        self.assertTrue(all((self.dest / s / "SKILL.md").is_file() for s in SKILLS))
        again = self.run_it()
        self.assertEqual(again.stdout.count("already installed"), len(SKILLS))

    def test_no_terminal_keeps_own_file(self):
        own = self.put_own()
        r = self.run_it()
        self.assertEqual((r.returncode, own.read_text()), (0, "mine"))
        self.assertIn("1 skipped", r.stdout)
        self.assertTrue((self.dest / "grilling").is_symlink())

    def test_no_keeps_yes_moves_to_backup(self):
        own = self.put_own()
        self.run_tty("n", "away")
        self.assertEqual(own.read_text(), "mine")
        self.run_tty("y", "away")
        self.assertTrue((self.dest / "away").is_symlink())
        saved = list((self.home / ".claude" / "skills-backup").glob("away.*/away/SKILL.md"))
        self.assertEqual([p.read_text() for p in saved], ["mine"])

    def test_broken_link_is_not_replaced(self):
        self.dest.mkdir(parents=True)
        (self.dest / "away").symlink_to("/nowhere")
        self.run_it("away")
        self.assertEqual(os.readlink(self.dest / "away"), "/nowhere")

    def test_bad_name_installs_nothing(self):
        for bad in ("nope", "../x"):
            self.assertEqual(self.run_it("away", bad).returncode, 1)
        self.assertFalse(self.dest.exists())

    def run_statusline(self, output):
        line = next(x for x in output.splitlines() if x.strip().startswith('"statusLine"'))
        command = json.loads("{" + line + "}")["statusLine"]["command"]
        data = {"model": {"display_name": "Model"}, "context_window": {"total_input_tokens": 50000, "context_window_size": 200000}}
        r = subprocess.run(command, shell=True, env=self.env, input=json.dumps(data), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("25% (50k/200k)", r.stdout)
        return command

    def test_without_herdr_only_the_status_line(self):
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("herdr: not found", r.stdout)
        self.assertFalse((self.home / ".config").exists())
        self.assertNotIn("statusline_wrap", self.run_statusline(r.stdout))

    def test_with_herdr_app_and_cli(self):
        (self.home / APP).mkdir(parents=True)
        (self.home / ".config" / "herdr").mkdir()
        r = self.run_it("statusline", "herdr")
        self.assertEqual(r.returncode, 0, r.stderr)
        for f in (PLUGIN + "/report_worktree.py", PLUGIN + "/statusline_wrap.py", APP + "/mods/my-agents/main.js",
                  APP + "/mods/my-agents/info.py", APP + "/layouts/my-layout.json"):
            self.assertTrue((self.home / f).is_file(), f)
        self.assertIn("herdr plugin link", r.stdout)
        self.assertIn("layout.switch", r.stdout)
        self.assertIn("statusline_wrap", self.run_statusline(r.stdout))
        self.assertEqual(self.run_it("statusline", "herdr").returncode, 0)
        self.assertFalse((self.home / ".claude" / "setup-backup").exists())
        self.assertFalse((self.home / ".claude" / "skills").exists())

    def test_other_content_is_kept_without_a_yes_and_backed_up_with_one(self):
        layout = self.home / APP / "layouts" / "my-layout.json"
        layout.parent.mkdir(parents=True)
        layout.write_text("mine")
        mod = self.home / APP / "mods" / "my-agents"
        mod.mkdir(parents=True)
        (mod / "main.js").write_text("my mod")
        for r in (self.run_it("herdr"), self.run_tty("n\nn", "herdr")):
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual((layout.read_text(), (mod / "main.js").read_text()), ("mine", "my mod"))
            self.assertEqual(sorted(p.name for p in mod.iterdir()), ["main.js"])
        self.run_tty("y\ny", "herdr")
        self.assertNotEqual(layout.read_text(), "mine")
        saved = self.home / ".claude" / "setup-backup"
        self.assertEqual(sorted(p.read_text() for p in saved.glob("*/*")), ["mine", "my mod"])

    def test_a_link_is_not_written_through(self):
        own = self.home / "own.py"
        own.write_text("mine")
        hook = self.home / ".claude" / "hooks" / "custom-statusline.py"
        hook.parent.mkdir(parents=True)
        hook.symlink_to(own)
        self.assertNotIn('"statusLine"', self.run_it("statusline").stdout)
        self.run_tty("y", "statusline")
        self.assertEqual((own.read_text(), hook.is_symlink()), ("mine", False))


if __name__ == "__main__":
    unittest.main()
