#!/usr/bin/env python3
"""teach: keeps a learner's lessons, cheat sheets and progress on disk, so a tutor can pick up
where they stopped.

Python 3.9+, standard library only, no network.

    $TEACH_HOME (default ~/learning-library/teach)
      <subject-slug>/
        progress.json        goal, plan, lessons, quiz results, what stuck, what to review, where we stopped
        lessons/01-<slug>.md
        cheatsheets/<slug>.md

Commands (each prints what it did; errors go to stderr with exit code 2):
    start <subject> [--goal TEXT] [--plan "topic; topic; ..."]
    list
    status <subject>
    lesson <subject> --title TEXT --file LESSON.md
    quiz <subject> --right CONCEPT ... --missed CONCEPT ...
    next <subject>
    cheatsheet <subject> --title TEXT --file SHEET.md
    stop <subject> --note TEXT
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import unicodedata

QUIZ_MIN, QUIZ_MAX = 3, 4
SHEET_MAX_WORDS = 500


class TeachError(Exception):
    pass


# ---------------------------------------------------------------- paths and files

def home() -> str:
    root = os.environ.get("TEACH_HOME") or os.path.join(os.path.expanduser("~"), "learning-library", "teach")
    return os.path.abspath(os.path.expanduser(root))


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60].strip("-")
    if not slug:
        raise TeachError("cannot make a folder name from %r" % text)
    return slug


def subject_dir(subject: str) -> str:
    return os.path.join(home(), slugify(subject))


def now() -> str:
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def load(subject: str) -> dict:
    path = os.path.join(subject_dir(subject), "progress.json")
    if not os.path.exists(path):
        raise TeachError("no subject %r yet in %s (start it with: teach.py start %r)" % (subject, home(), subject))
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(p: dict) -> None:
    d = os.path.join(home(), p["slug"])
    os.makedirs(d, exist_ok=True)
    p["updated"] = now()
    tmp = os.path.join(d, "progress.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, os.path.join(d, "progress.json"))


def read_file(path: str) -> str:
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise TeachError("cannot read %s: %s" % (path, e))


def norm(concept: str) -> str:
    return " ".join(concept.lower().split())


# ---------------------------------------------------------------- lesson checks

def section(text: str, title_re: str) -> str | None:
    """The body of the first '## <title>' section matching title_re, up to the next ## heading."""
    m = re.search(r"^##\s+(%s)\b.*$" % title_re, text, re.I | re.M)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def quiz_questions(text: str) -> list:
    body = section(text, "quiz")
    if body is None:
        return []
    return [m.group(1).strip() for m in re.finditer(r"^\s*\d+[.)]\s+(.+)$", body, re.M)]


def check_lesson(text: str, review: list) -> list:
    """Problems with a lesson, empty when it is fine."""
    problems = []
    qs = quiz_questions(text)
    if section(text, "quiz") is None:
        problems.append("the lesson has no '## Quiz' section at the end")
    elif not QUIZ_MIN <= len(qs) <= QUIZ_MAX:
        problems.append("the quiz has %d numbered questions; it needs %d or %d" % (len(qs), QUIZ_MIN, QUIZ_MAX))
    else:
        after = text[re.search(r"^##\s+quiz\b", text, re.I | re.M).end():]
        if re.search(r"^##\s", after, re.M) and not re.search(r"^##\s+answers?\b", after, re.I | re.M):
            problems.append("the quiz must be the last section (an '## Answers' section may follow it)")
    if review:
        body = section(text, "review") or ""
        low = norm(body)
        missing = [c for c in review if norm(c) not in low]
        if missing:
            problems.append("the lesson must start with a '## Review' section that goes back over what was "
                            "missed last time; not covered: " + ", ".join(missing))
    return problems


# ---------------------------------------------------------------- commands

def cmd_start(a) -> None:
    slug = slugify(a.subject)
    path = os.path.join(home(), slug, "progress.json")
    if os.path.exists(path):
        p = load(a.subject)
        print("Already learning %s; picking up where you stopped." % p["subject"])
        print_status(p)
        return
    plan = [t.strip() for t in (a.plan or "").split(";") if t.strip()]
    p = {"subject": a.subject, "slug": slug, "goal": a.goal or "", "created": now(), "updated": now(),
         "plan": plan, "lessons": [], "stuck": [], "review": [], "cheatsheets": [], "stopped": None}
    for sub in ("lessons", "cheatsheets"):
        os.makedirs(os.path.join(home(), slug, sub), exist_ok=True)
    save(p)
    print("Started %s in %s" % (a.subject, os.path.join(home(), slug)))
    print_status(p)


def cmd_list(a) -> None:
    root = home()
    names = sorted(n for n in os.listdir(root) if os.path.exists(os.path.join(root, n, "progress.json"))) \
        if os.path.isdir(root) else []
    if not names:
        print("No subjects yet in %s" % root)
        return
    for n in names:
        with open(os.path.join(root, n, "progress.json"), encoding="utf-8") as f:
            p = json.load(f)
        print("%s: %d lessons, %d to review, updated %s" % (p["subject"], len(p["lessons"]), len(p["review"]),
                                                             p["updated"][:10]))


def next_lesson_number(p: dict) -> int:
    return len(p["lessons"]) + 1


def next_topic(p: dict) -> str:
    n = next_lesson_number(p)
    return p["plan"][n - 1] if n <= len(p["plan"]) else ""


def print_status(p: dict) -> None:
    d = os.path.join(home(), p["slug"])
    print("Subject: %s" % p["subject"] + (" (goal: %s)" % p["goal"] if p["goal"] else ""))
    if p["lessons"]:
        last = p["lessons"][-1]
        quiz = "quiz done" if last.get("quiz") else "quiz not taken yet"
        print("Last lesson: %d. %s (%s, %s) - %s" % (last["n"], last["title"], last["date"][:10], quiz,
                                                     os.path.join(d, last["file"])))
    else:
        print("No lessons yet.")
    if p.get("stopped"):
        print("Where you stopped: %s (%s)" % (p["stopped"]["note"], p["stopped"]["date"][:10]))
    if p["lessons"] and not p["lessons"][-1].get("quiz"):
        print("Next: take the quiz at the end of lesson %d." % p["lessons"][-1]["n"])
    else:
        topic = next_topic(p)
        print("Next: lesson %d%s" % (next_lesson_number(p), ": " + topic if topic else ""))
    if p["review"]:
        print("To review in the next lesson: " + ", ".join(p["review"]))
    if p["stuck"]:
        print("What stuck: " + ", ".join(p["stuck"]))
    if p["plan"]:
        print("Plan: " + "; ".join("%s%d. %s" % ("[done] " if i < len(p["lessons"]) else "", i + 1, t)
                                    for i, t in enumerate(p["plan"])))
    if p["cheatsheets"]:
        print("Cheat sheets: " + ", ".join(os.path.join(d, c) for c in p["cheatsheets"]))


def cmd_status(a) -> None:
    print_status(load(a.subject))


def cmd_lesson(a) -> None:
    p = load(a.subject)
    if p["lessons"] and not p["lessons"][-1].get("quiz"):
        raise TeachError("lesson %d's quiz has not been recorded yet; record it with: teach.py quiz" %
                         p["lessons"][-1]["n"])
    text = read_file(a.file)
    problems = check_lesson(text, p["review"])
    if problems:
        raise TeachError("lesson not saved:\n- " + "\n- ".join(problems))
    n = next_lesson_number(p)
    rel = os.path.join("lessons", "%02d-%s.md" % (n, slugify(a.title)))
    path = os.path.join(home(), p["slug"], rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text if text.endswith("\n") else text + "\n")
    p["lessons"].append({"n": n, "title": a.title, "file": rel, "date": now(), "reviewed": list(p["review"]),
                         "questions": quiz_questions(text), "quiz": None})
    p["stopped"] = {"lesson": n, "note": "read lesson %d (%s); quiz not taken yet" % (n, a.title), "date": now()}
    save(p)
    print("Saved lesson %d: %s" % (n, path))


def cmd_quiz(a) -> None:
    p = load(a.subject)
    if not p["lessons"]:
        raise TeachError("no lesson yet to record a quiz for")
    last = p["lessons"][-1]
    if last.get("quiz"):
        raise TeachError("lesson %d's quiz is already recorded" % last["n"])
    right, missed = a.right or [], a.missed or []
    total = len(right) + len(missed)
    if not QUIZ_MIN <= total <= QUIZ_MAX:
        raise TeachError("a quiz has %d or %d questions; got %d answers" % (QUIZ_MIN, QUIZ_MAX, total))
    if last.get("questions") and total != len(last["questions"]):
        raise TeachError("lesson %d asked %d questions; got %d answers" % (last["n"], len(last["questions"]), total))
    last["quiz"] = {"date": now(), "right": right, "missed": missed}
    review = [c for c in p["review"] if norm(c) not in {norm(r) for r in right}]
    for c in missed:
        if norm(c) not in {norm(r) for r in review}:
            review.append(c)
    stuck = [c for c in p["stuck"] if norm(c) not in {norm(m) for m in missed}]
    for c in right:
        if norm(c) not in {norm(s) for s in stuck}:
            stuck.append(c)
    p["review"], p["stuck"] = review, stuck
    p["stopped"] = {"lesson": last["n"], "note": "finished lesson %d (%s): %d of %d right" %
                    (last["n"], last["title"], len(right), total), "date": now()}
    save(p)
    print("Lesson %d quiz: %d of %d right." % (last["n"], len(right), total))
    if p["review"]:
        print("The next lesson starts by reviewing: " + ", ".join(p["review"]))


def cmd_next(a) -> None:
    p = load(a.subject)
    if p["lessons"] and not p["lessons"][-1].get("quiz"):
        print("Lesson %d's quiz comes first." % p["lessons"][-1]["n"])
        return
    topic = next_topic(p)
    print("Next lesson: %d%s" % (next_lesson_number(p), ": " + topic if topic else " (pick the next topic)"))
    if p["review"]:
        print("It must open with '## Review' covering: " + ", ".join(p["review"]))
    print("It must end with '## Quiz' of %d or %d numbered questions." % (QUIZ_MIN, QUIZ_MAX))


def cmd_cheatsheet(a) -> None:
    p = load(a.subject)
    text = read_file(a.file)
    words = len(re.findall(r"\w+", text))
    if words > SHEET_MAX_WORDS:
        raise TeachError("a cheat sheet fits on one page: %d words, at most %d" % (words, SHEET_MAX_WORDS))
    if words < 20:
        raise TeachError("the cheat sheet is nearly empty (%d words)" % words)
    rel = os.path.join("cheatsheets", slugify(a.title) + ".md")
    path = os.path.join(home(), p["slug"], rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text if text.endswith("\n") else text + "\n")
    if rel not in p["cheatsheets"]:
        p["cheatsheets"].append(rel)
    save(p)
    print("Saved cheat sheet (%d words): %s" % (words, path))


def cmd_stop(a) -> None:
    p = load(a.subject)
    n = p["lessons"][-1]["n"] if p["lessons"] else 0
    p["stopped"] = {"lesson": n, "note": a.note, "date": now()}
    save(p)
    print("Noted where you stopped: %s" % a.note)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Keep a learner's lessons, cheat sheets and progress.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("subject"); s.add_argument("--goal"); s.add_argument("--plan")
    sub.add_parser("list")
    for name in ("status", "next"):
        sub.add_parser(name).add_argument("subject")
    s = sub.add_parser("lesson"); s.add_argument("subject"); s.add_argument("--title", required=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("quiz"); s.add_argument("subject")
    s.add_argument("--right", nargs="*", default=[]); s.add_argument("--missed", nargs="*", default=[])
    s = sub.add_parser("cheatsheet"); s.add_argument("subject"); s.add_argument("--title", required=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("stop"); s.add_argument("subject"); s.add_argument("--note", required=True)
    a = ap.parse_args(argv)
    try:
        globals()["cmd_" + a.cmd](a)
    except TeachError as e:
        print("teach: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
