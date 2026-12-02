import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from tutor import authorship, techs
from tutor.blocks import find_blocks
from tutor.state import load_config, validate_settings

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "tutor.py"

PY = "def f(x):\n" + "".join(f"    y{i} = x + {i}\n" for i in range(7)) + "    return x\n"
JAVA = ("class A {\n    void f() {\n" + "".join(f"        int a{i} = {i};\n" for i in range(7))
        + "    }\n}\n")
DOCKER_SPACED = """FROM debian:bullseye

RUN apt-get update && \\
    apt-get install -y nginx

COPY conf/nginx.conf /etc/nginx/nginx.conf

COPY tools/setup.sh /setup.sh

RUN chmod +x /setup.sh

EXPOSE 443

ENTRYPOINT ["/setup.sh"]
"""


def git(p, *args):
    return subprocess.run(["git", *args], cwd=p, capture_output=True, text=True)


class TestTechOf(unittest.TestCase):
    def test_detection(self):
        cases = {"srcs/nginx/Dockerfile": "Docker", "Dockerfile.dev": "Docker",
                 "docker-compose.yml": "Docker", "conf/app.yml": "YAML",
                 "tools/setup.sh": "Shell", "Makefile": "Makefile", "a/b.py": "Python",
                 "A.java": "Java", "x.h": "C", "README.md": None}
        for rel, tech in cases.items():
            self.assertEqual(techs.tech_of(rel), tech, rel)

    def test_count_and_canonical(self):
        self.assertEqual(techs.count(["a.py", "b.py", "Dockerfile", "x.md"]),
                         {"Python": 2, "Docker": 1})
        self.assertEqual(techs.canonical("docker"), "Docker")
        self.assertIsNone(techs.canonical("cobol"))

    def test_validate(self):
        today = date.today()
        self.assertEqual(validate_settings({"techs": ["Docker"]}, today), [])
        self.assertTrue(validate_settings({"techs": ["Cobol"]}, today))
        self.assertTrue(validate_settings({"techs": []}, today))


class TestIgnore(unittest.TestCase):
    def test_patterns(self):
        pats = ["src/provided/", "*.java", "lib/utils.py", "vendor"]
        self.assertTrue(techs.ignored("src/provided/a.py", pats))
        self.assertTrue(techs.ignored("deep/X.java", pats))
        self.assertTrue(techs.ignored("lib/utils.py", pats))
        self.assertTrue(techs.ignored("a/vendor/b.py", pats))
        self.assertFalse(techs.ignored("src/mine.py", pats))
        self.assertFalse(techs.ignored("other/lib/utils.py", pats))
        self.assertTrue(techs.ignored(".tutorignore", []))

    def test_load_skips_comments_and_negations(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".tutorignore").write_text("# given\nsrc/given/\n\n!keep.py\n")
            self.assertEqual(techs.load_ignore(Path(d)), ["src/given/"])


class TestDockerfileBlocks(unittest.TestCase):
    def test_blank_lines_between_instructions(self):
        lines = DOCKER_SPACED.splitlines(True)
        blocks = find_blocks("srcs/nginx/Dockerfile", lines, 5, 15)
        self.assertIn((2, 14), blocks)  # RUN (2 lines) to ENTRYPOINT: 7 lines
        for start, end in blocks:
            self.assertNotEqual(lines[start].strip()[:4], "FROM")
            self.assertFalse(lines[start].startswith("    "))  # never inside an instruction

    def test_long_stage_gives_windows_up_to_max(self):
        lines = ["FROM a\n"] + [f"RUN echo {i}\n" for i in range(20)]
        blocks = find_blocks("Dockerfile", lines, 5, 15)
        self.assertTrue(blocks)
        sizes = [end - start for start, end in blocks]
        self.assertEqual(max(sizes), 15)
        self.assertTrue(all(5 <= n <= 15 for n in sizes))

    def test_stages_are_separate(self):
        lines = (["FROM a AS build\n"] + [f"RUN b{i}\n" for i in range(3)]
                 + ["FROM b\n"] + [f"RUN c{i}\n" for i in range(3)])
        self.assertEqual(find_blocks("Dockerfile", lines, 5, 15), [])


class TestPick(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.p = Path(self._tmp.name)
        git(self.p, "init", "-q")
        git(self.p, "config", "user.email", "me@example.com")
        git(self.p, "config", "user.name", "Me")

    def picks(self, cfg):
        seen = set()
        for seed in range(15):
            res = authorship.pick_block(self.p, random.Random(seed), cfg)
            if res:
                seen.add(res[0])
        return seen

    def test_untracked_dockerfile_is_picked(self):
        (self.p / "srcs").mkdir()
        (self.p / "srcs" / "Dockerfile").write_text(DOCKER_SPACED)
        self.assertEqual(self.picks(load_config()), {"srcs/Dockerfile"})

    def test_techs_and_ignore_filter(self):
        (self.p / "given").mkdir()
        (self.p / "given" / "helper.py").write_text(PY)
        (self.p / "A.java").write_text(JAVA)
        (self.p / "mine.py").write_text(PY)
        (self.p / "Dockerfile").write_text(DOCKER_SPACED)
        git(self.p, "add", "-A")
        git(self.p, "commit", "-qm", "init")
        cfg = dict(load_config(), techs=["Python"])
        self.assertEqual(self.picks(cfg), {"mine.py", "given/helper.py"})
        (self.p / ".tutorignore").write_text("given/\n")
        self.assertEqual(self.picks(cfg), {"mine.py"})
        self.assertEqual(self.picks(dict(cfg, techs=["Docker"])), {"Dockerfile"})

    def test_gitignored_untracked_never_picked(self):
        (self.p / ".gitignore").write_text("build/\n")
        (self.p / "build").mkdir()
        (self.p / "build" / "gen.py").write_text(PY)
        self.assertEqual(self.picks(load_config()), set())


class TestTechsCli(unittest.TestCase):
    def test_on_with_techs_and_listing(self):
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d) / "p"
            proj.mkdir()
            git(proj, "init", "-q")
            git(proj, "config", "user.email", "me@example.com")
            (proj / "Dockerfile").write_text(DOCKER_SPACED)
            (proj / "a.py").write_text(PY)
            env = dict(os.environ, TUTOR_HOME=str(Path(d) / "home"))
            env.pop("CLAUDE_PROJECT_DIR", None)
            run = lambda *a: subprocess.run([sys.executable, str(CLI), *a, "--project", str(proj)],
                                            capture_output=True, text=True, env=env)
            r = run("techs")
            self.assertIn("Docker (1)", r.stdout)
            self.assertIn("Python (1)", r.stdout)
            future = (date.today() + timedelta(days=7)).isoformat()
            r = run("on", "--deadline", future, "--techs", "docker")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Technologies tested: Docker", r.stdout)
            self.assertIn("Files given with the subject?", r.stdout)
            r = run("config", "--techs", "Cobol")
            self.assertEqual(r.returncode, 1)
            self.assertIn("techs", r.stdout)


if __name__ == "__main__":
    unittest.main()
