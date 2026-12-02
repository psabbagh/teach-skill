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


def lesson(n_questions=3, review=None, extra_after="", predict=True):
    parts = ["# Lesson\n"]
    if review is not None:
        parts.append("## Review\n" + "\n".join("Back to %s: ..." % c for c in review) + "\n")
    if predict:
        parts.append("## Predict\nWhat do you think happens if ...?\n")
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

    def ready(self, subject, plan):
        self.run_cli("probe", subject, "--asked", "2", "--knows", "tables", "--edge", "queries")
        self.run_cli("plan", subject, "--plan", plan)
        self.run_cli("plan", subject, "--confirm")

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
        self.assertIn("no '## Quiz'", " ".join(T.check_lesson("# L\n## Idea\ntext\n", [])))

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
        self.run_cli("start", "SQL", "--goal", "query my own data")
        self.ready("SQL", "SELECT; WHERE <- SELECT; JOIN <- 1")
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
        self.run_cli("start", "Spanish")
        self.ready("Spanish", "greetings; numbers")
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


class LessonShape(unittest.TestCase):
    def test_predict_comes_first(self):
        self.assertIn("no '## Predict'", " ".join(T.check_lesson(lesson(3, predict=False), [])))
        late = "# L\n## The idea\nx\n## Predict\nWhat?\n## Quiz\n1. a?\n2. b?\n3. c?\n"
        self.assertIn("before the teaching", " ".join(T.check_lesson(late, [])))
        no_q = "# L\n## Predict\nGuess.\n## Idea\nx\n## Quiz\n1. a?\n2. b?\n3. c?\n"
        self.assertIn("no question", " ".join(T.check_lesson(no_q, [])))
        self.assertEqual(T.check_lesson(lesson(3, review=["joins"]), ["joins"]), [])


class Plan(unittest.TestCase):
    def test_plan_order_and_known_topics(self):
        topics, needs = T.parse_plan("rows; SELECT <- rows; JOIN <- 1, select", [], [])
        self.assertEqual(topics, ["rows", "SELECT", "JOIN"])
        self.assertEqual(needs, [[], [0], [0, 1]])
        for bad in ("SELECT <- rows; rows", "a <- a", "a; b <- 9", "a; b <- nothing", "a; a"):
            with self.assertRaises(T.TeachError, msg=bad):
                T.parse_plan(bad, [], [])
        with self.assertRaises(T.TeachError) as e:
            T.parse_plan("tables; SELECT", [], ["Tables"])
        self.assertIn("already know", str(e.exception))
        # replanning keeps taught topics in front and may build on them by name
        topics, needs = T.parse_plan("JOIN <- select", ["rows", "SELECT"], [])
        self.assertEqual(topics, ["rows", "SELECT", "JOIN"])
        self.assertEqual(needs[2], [1])


class NewFlow(Base):
    def test_start_refuses_a_plan_before_the_probe(self):
        self.assertIn("probe", self.run_cli("start", "SQL", "--plan", "a; b", ok=False).stderr)

    def test_probe_limits(self):
        self.run_cli("start", "SQL")
        self.run_cli("probe", "SQL", "--asked", "1", "--knows", "x", ok=False)
        self.run_cli("probe", "SQL", "--asked", "7", "--knows", "x", ok=False)
        self.run_cli("probe", "SQL", "--asked", "3", ok=False)
        self.run_cli("probe", "SQL", "--asked", "3", "--knows", "x", "--edge", "x", ok=False)
        self.run_cli("probe", "SQL", "--asked", "3", "--knows", "tables", "--edge", "joins")
        self.assertEqual(self.progress()["probe"]["edge"], ["joins"])

    def test_first_lesson_needs_probe_and_confirmed_plan(self):
        self.run_cli("start", "SQL")
        l1 = self.write("l1.md", lesson(3))
        self.assertIn("probe", self.run_cli("lesson", "SQL", "--title", "a", "--file", l1, ok=False).stderr)
        self.assertIn("probe", self.run_cli("plan", "SQL", "--plan", "a; b", ok=False).stderr)
        self.run_cli("plan", "SQL", "--plan", "a; b", "--no-probe", "never heard of it")
        self.assertEqual(self.progress()["probe"]["skipped"], "never heard of it")
        r = self.run_cli("lesson", "SQL", "--title", "a", "--file", l1, ok=False)
        self.assertIn("get a yes", r.stderr)
        self.assertIn("not confirmed", self.run_cli("status", "SQL").stdout)
        self.run_cli("plan", "SQL", "--confirm")
        self.run_cli("lesson", "SQL", "--title", "a", "--file", l1)
        # replanning after a lesson keeps lesson 1 and needs no new yes
        self.run_cli("quiz", "SQL", "--right", "x", "y", "z")
        self.run_cli("plan", "SQL", "--plan", "c <- a; d <- c")
        p = self.progress()
        self.assertEqual(p["plan"], ["a", "c", "d"])
        self.assertTrue(p["plan_confirmed"])
        self.assertIn("2: c", self.run_cli("next", "SQL").stdout)

    def test_confidence_groups(self):
        self.run_cli("start", "SQL")
        self.ready("SQL", "SELECT; WHERE")
        self.run_cli("lesson", "SQL", "--title", "SELECT", "--file", self.write("l.md", lesson(4)))
        self.run_cli("quiz", "SQL", "--right", "a", "--shaky", "a", "--missed", "b", "c", ok=False)
        r = self.run_cli("quiz", "SQL", "--right", "star", "--shaky", "aliases", "--sure-wrong", "null",
                         "--dont-know", "distinct")
        self.assertIn("Sure but wrong", r.stdout)
        p = self.progress()
        self.assertEqual(p["stuck"], ["star"])
        self.assertEqual(p["review"], ["aliases", "null", "distinct"])
        out = self.run_cli("next", "SQL").stdout
        self.assertIn("aliases (right but unsure)", out)
        self.assertIn("null (sure but wrong", out)
        self.assertIn("Predict", out)
        # a shaky concept answered right and sure later moves to what stuck
        self.run_cli("lesson", "SQL", "--title", "WHERE", "--file",
                     self.write("l2.md", lesson(3, review=["aliases", "null", "distinct"])))
        self.run_cli("quiz", "SQL", "--right", "aliases", "null", "--shaky", "star")
        p = self.progress()
        self.assertEqual(p["review"], ["distinct", "star"])
        self.assertEqual(p["stuck"], ["aliases", "null"])
        self.assertNotIn("aliases", p["why"])

    def learned(self):
        self.run_cli("start", "SQL")
        self.ready("SQL", "SELECT; WHERE")
        self.run_cli("lesson", "SQL", "--title", "SELECT", "--file", self.write("l.md", lesson(3)))
        self.run_cli("quiz", "SQL", "--right", "select", "where", "--missed", "join")

    def test_practice_rules(self):
        self.run_cli("start", "SQL")
        self.ready("SQL", "SELECT; WHERE")
        self.assertIn("at least two", self.run_cli("practice", "start", "SQL", ok=False).stderr)
        self.run_cli("lesson", "SQL", "--title", "SELECT", "--file", self.write("l.md", lesson(3)))
        self.run_cli("quiz", "SQL", "--right", "select", "where", "--missed", "join")
        self.run_cli("practice", "log", "SQL", "--concept", "join", "--question", "q", "--result", "right",
                     "--hints", "0", ok=False)  # nothing open
        out = self.run_cli("practice", "start", "SQL").stdout
        self.assertTrue(out.split("weakest first: ")[1].startswith("join"))
        self.run_cli("practice", "start", "SQL", ok=False)
        log = lambda c, q, res="right", h="0", ok=True: self.run_cli(
            "practice", "log", "SQL", "--concept", *c.split("+"), "--question", q, "--result", res,
            "--hints", h, ok=ok)
        self.assertIn("not from past lessons", log("pivot", "a new one?", ok=False).stderr)
        self.assertIn("asked before", log("join", "Question 1?", ok=False).stderr)  # a lesson's quiz question
        log("join+select", "Which rows survive an inner join of A and B?")
        self.assertIn("last problem too", log("join", "Another join one?", ok=False).stderr)
        self.assertIn("asked before", log("where", "which rows survive an INNER join of a and b", ok=False).stderr)
        log("where", "Filter shipped orders?", h="6", ok=False)
        log("where", "Filter shipped orders?")
        self.run_cli("lesson", "SQL", "--title", "x", "--file", self.write("l2.md", lesson(3, review=["join"])),
                     ok=False)  # no lesson while practice is open
        self.run_cli("practice", "end", "SQL")
        p = self.progress()
        self.assertEqual(p["review"], [])
        self.assertIn("join", p["stuck"])
        self.assertIn("join", p["practiced"])

    def test_practice_retests(self):
        self.learned()
        self.run_cli("practice", "start", "SQL")
        log = lambda c, q, res="right", h="0": self.run_cli(
            "practice", "log", "SQL", "--concept", c, "--question", q, "--result", res, "--hints", h)
        log("join", "j1?", res="missed")
        log("select", "s1?", h="3")          # right, but hint-heavy
        log("where", "w1?", res="shaky")
        r = self.run_cli("practice", "end", "SQL", ok=False)
        for c in ("join", "select", "where"):
            self.assertIn(c, r.stderr)
        log("join", "j2?")
        log("select", "s2?", h="1")
        r = self.run_cli("practice", "end", "SQL", ok=False)
        self.assertIn("where", r.stderr)
        self.assertNotIn("join", r.stderr)
        # stopping early is allowed, and what was left goes into review
        self.run_cli("practice", "end", "SQL", "--unfinished")
        p = self.progress()
        self.assertEqual(p["review"], ["where"])
        self.assertEqual(p["why"]["where"], "practice-shaky")
        self.assertTrue(p["practice"][-1]["unfinished"])
        self.assertIn("join", p["stuck"])

    def test_notes_search_and_sources(self):
        lib = os.path.join(self.tmp.name, "lib")
        os.makedirs(os.path.join(lib, "notes"))
        note = os.path.join(lib, "notes", "negotiation-abc.md")
        with open(note, "w", encoding="utf-8") as f:
            f.write("---\ntitle: Never Split The Difference\ntopics: negotiation\none_line: Mirror, label.\n"
                    "---\n## The Method\n1. Mirror.\n")
        self.env["LEARNING_LIBRARY"] = lib
        out = self.run_cli("notes", "negotiation").stdout
        self.assertIn(note, out)
        self.assertIn("Mirror, label.", out)
        self.assertIn("mention", self.run_cli("notes", "cooking").stdout)
        self.run_cli("start", "Negotiation", "--from-notes", os.path.join(lib, "nope.md"), ok=False)
        self.run_cli("start", "Negotiation", "--from-notes", note)
        self.assertEqual(self.progress("negotiation")["sources"], [note])
        self.assertIn(note, self.run_cli("status", "Negotiation").stdout)

    def test_old_progress_files_still_load(self):
        os.makedirs(os.path.join(self.home, "sql"))
        old = {"subject": "SQL", "slug": "sql", "goal": "", "created": "2026-12-01T00:00:00",
               "updated": "2026-12-01T00:00:00", "plan": ["a", "b"], "lessons": [], "stuck": [],
               "review": [], "cheatsheets": [], "stopped": None}
        with open(os.path.join(self.home, "sql", "progress.json"), "w", encoding="utf-8") as f:
            json.dump(old, f)
        self.assertIn("SQL: 0 lessons", self.run_cli("list").stdout)
        self.run_cli("status", "SQL")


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
