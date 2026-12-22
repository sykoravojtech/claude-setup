"""Tests install.sh in a temporary home folder. Run: python3 tests/test_install.py"""
import os, pty, subprocess, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = sorted(p.parent.name for p in REPO.glob("skills/*/SKILL.md"))


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "my home"
        self.home.mkdir()
        self.dest = self.home / ".claude" / "skills"
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}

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


if __name__ == "__main__":
    unittest.main()
