"""teach.py: state on disk, the lesson checks, quizzes feeding the next lesson, cheat sheets, and where
you stopped surviving a fresh process. Run: python3 -m unittest discover teach/tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "teach.py"
sys.path.insert(0, str(SCRIPT.parent))
import teach as T  # noqa: E402


def lesson(n_questions=3, review=None, extra_after=""):
    parts = ["# Lesson\n"]
    if review is not None:
        parts.append("## Review\n" + "\n".join("Back to %s: ..." % c for c in review) + "\n")
    parts.append("## The idea\nSome teaching.\n\n## Quiz\n")
    parts.append("".join("%d. Question %d?\n" % (i, i) for i in range(1, n_questions + 1)))
    return "".join(parts) + extra_after


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, TEACH_HOME=os.path.join(self.tmp.name, "teach"))
        self.home = self.env["TEACH_HOME"]

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args, ok=True):
        r = subprocess.run([sys.executable, str(SCRIPT)] + list(args), env=self.env,
                           capture_output=True, text=True)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        else:
            self.assertEqual(r.returncode, 2, r.stdout)
        return r

    def write(self, name, text):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def progress(self, slug="sql"):
        with open(os.path.join(self.home, slug, "progress.json"), encoding="utf-8") as f:
            return json.load(f)


class LessonChecks(unittest.TestCase):
    def test_quiz_needs_three_or_four_questions(self):
        self.assertEqual(T.check_lesson(lesson(3), []), [])
        self.assertEqual(T.check_lesson(lesson(4), []), [])
        self.assertTrue(T.check_lesson(lesson(2), []))
        self.assertTrue(T.check_lesson(lesson(5), []))

    def test_no_quiz_section(self):
        self.assertIn("no '## Quiz'", T.check_lesson("# L\n## Idea\ntext\n", [])[0])

    def test_quiz_must_end_the_lesson(self):
        self.assertTrue(T.check_lesson(lesson(3, extra_after="\n## More teaching\ntext\n"), []))
        self.assertEqual(T.check_lesson(lesson(3, extra_after="\n## Answers\n1. a\n"), []), [])

    def test_missed_concepts_must_be_reviewed(self):
        self.assertTrue(T.check_lesson(lesson(3), ["JOIN order"]))
        self.assertTrue(T.check_lesson(lesson(3, review=["something else"]), ["JOIN order"]))
        self.assertEqual(T.check_lesson(lesson(3, review=["join  ORDER"]), ["JOIN order"]), [])

    def test_slug_cannot_escape_the_folder(self):
        self.assertEqual(T.slugify("../../etc"), "etc")
        self.assertEqual(T.slugify("Spanish, B1!"), "spanish-b1")
        with self.assertRaises(T.TeachError):
            T.slugify("../..")


class Flow(Base):
    def test_default_home_is_the_learning_library(self):
        env = dict(os.environ)
        env.pop("TEACH_HOME", None)
        out = subprocess.run([sys.executable, "-c", "import sys;sys.path.insert(0,%r);import teach;print(teach.home())"
                              % str(SCRIPT.parent)], env=env, capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, os.path.join(os.path.expanduser("~"), "learning-library", "teach"))

    def test_whole_flow(self):
        self.run_cli("start", "SQL", "--goal", "query my own data", "--plan", "SELECT; WHERE; JOIN")
        for sub in ("lessons", "cheatsheets"):
            self.assertTrue(os.path.isdir(os.path.join(self.home, "sql", sub)))
        # lesson 1, quiz with one miss
        self.run_cli("lesson", "SQL", "--title", "SELECT", "--file", self.write("l1.md", lesson(3)))
        self.assertTrue(os.path.exists(os.path.join(self.home, "sql", "lessons", "01-select.md")))
        # no second lesson before the quiz is recorded
        r = self.run_cli("lesson", "SQL", "--title", "WHERE", "--file", self.write("l2.md", lesson(3)), ok=False)
        self.assertIn("quiz has not been recorded", r.stderr)
        # quiz must have 3 or 4 answers, matching the lesson
        self.run_cli("quiz", "SQL", "--right", "a", "--missed", "b", ok=False)
        self.run_cli("quiz", "SQL", "--right", "a", "b", "c", "d", ok=False)
        r = self.run_cli("quiz", "SQL", "--right", "star", "columns", "--missed", "aliases")
        self.assertIn("aliases", r.stdout)
        p = self.progress()
        self.assertEqual(p["review"], ["aliases"])
        self.assertEqual(p["stuck"], ["star", "columns"])
        # next names the review and the planned topic
        out = self.run_cli("next", "SQL").stdout
        self.assertIn("2: WHERE", out)
        self.assertIn("aliases", out)
        # a lesson that skips the review is refused; one that covers it is saved
        r = self.run_cli("lesson", "SQL", "--title", "WHERE", "--file", self.write("l2.md", lesson(4)), ok=False)
        self.assertIn("aliases", r.stderr)
        self.run_cli("lesson", "SQL", "--title", "WHERE", "--file", self.write("l2.md", lesson(4, review=["aliases"])))
        self.run_cli("quiz", "SQL", "--right", "aliases", "filters", "and-or", "--missed", "null")
        p = self.progress()
        self.assertEqual(p["review"], ["null"])
        self.assertIn("aliases", p["stuck"])
        self.assertEqual(p["lessons"][1]["reviewed"], ["aliases"])

    def test_where_you_stopped_survives_a_new_process(self):
        self.run_cli("start", "Spanish", "--plan", "greetings; numbers")
        self.run_cli("lesson", "Spanish", "--title", "greetings", "--file", self.write("l.md", lesson(3)))
        self.run_cli("stop", "Spanish", "--note", "halfway through the quiz")
        out = self.run_cli("status", "Spanish").stdout  # a fresh process reads it back from disk
        self.assertIn("halfway through the quiz", out)
        self.assertIn("take the quiz at the end of lesson 1", out)
        self.assertIn("01-greetings.md", out)
        out = self.run_cli("start", "Spanish").stdout
        self.assertIn("picking up where you stopped", out)
        self.assertIn("Spanish: 1 lessons", self.run_cli("list").stdout)

    def test_cheatsheet_is_one_page(self):
        self.run_cli("start", "SQL")
        self.run_cli("cheatsheet", "SQL", "--title", "Joins", "--file", self.write("s.md", "word " * 600), ok=False)
        self.run_cli("cheatsheet", "SQL", "--title", "Joins", "--file", self.write("s.md", "word " * 5), ok=False)
        self.run_cli("cheatsheet", "SQL", "--title", "Joins", "--file", self.write("s.md", "# Joins\n" + "word " * 100))
        self.assertTrue(os.path.exists(os.path.join(self.home, "sql", "cheatsheets", "joins.md")))
        self.assertIn("joins.md", self.run_cli("status", "SQL").stdout)

    def test_unknown_subject(self):
        self.assertIn("no subject", self.run_cli("status", "Nope", ok=False).stderr)


class Metadata(unittest.TestCase):
    def test_frontmatter_and_openai_yaml(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: teach\n"))
        y = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("$teach", y)
        short = [l for l in y.splitlines() if "short_description" in l][0].split('"')[1]
        self.assertTrue(25 <= len(short) <= 64, short)


if __name__ == "__main__":
    unittest.main()
