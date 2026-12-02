#!/usr/bin/env python3
"""teach: keeps a learner's lessons, cheat sheets, practice and progress on disk, so a tutor can pick up
where they stopped.

Python 3.9+, standard library only, no network.

    $TEACH_HOME (default ~/learning-library/teach)
      <subject-slug>/
        progress.json        goal, what they already know, the plan, lessons, quiz results, practice,
                             what stuck, what to review, where we stopped
        lessons/01-<slug>.md
        cheatsheets/<slug>.md

Commands (each prints what it did; errors go to stderr with exit code 2):
    start <subject> [--goal TEXT] [--from-notes NOTES.md ...]
    probe <subject> --asked N [--knows CONCEPT ...] [--edge CONCEPT ...]
    plan <subject> [--plan "topic; topic <- earlier topic; ..."] [--no-probe REASON] [--confirm]
    list
    status <subject>
    next <subject>
    lesson <subject> --title TEXT --file LESSON.md
    quiz <subject> [--right C ...] [--shaky C ...] [--missed C ...] [--sure-wrong C ...] [--dont-know C ...]
    practice start <subject>
    practice log <subject> --concept C [C ...] --question TEXT --result right|shaky|missed --hints N
    practice end <subject> [--unfinished]
    cheatsheet <subject> --title TEXT --file SHEET.md
    notes [WORD ...]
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
PROBE_MIN, PROBE_MAX = 2, 6
HINT_MAX = 5          # rungs on the hint ladder, 0 = no hint
HINT_HEAVY = 3        # this many rungs or more means the problem was over their edge
RESULTS = ("right", "shaky", "missed")

# why a concept is up for review, as recorded by `quiz` and `practice end`
WHY = {
    "missed": "missed",
    "shaky": "right but unsure",
    "sure-wrong": "sure but wrong: likely a wrong idea, re-teach it from another angle",
    "dont-know": "said they didn't know",
    "practice-missed": "missed in practice",
    "practice-shaky": "unsure in practice",
    "practice-hints": "needed a lot of hints in practice",
}


class TeachError(Exception):
    pass


# ---------------------------------------------------------------- paths and files

def home() -> str:
    root = os.environ.get("TEACH_HOME") or os.path.join(os.path.expanduser("~"), "learning-library", "teach")
    return os.path.abspath(os.path.expanduser(root))


def library() -> str:
    root = os.environ.get("LEARNING_LIBRARY") or os.path.join(os.path.expanduser("~"), "learning-library")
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


def defaults(p: dict) -> dict:
    """Fill in fields that older progress files do not have."""
    p.setdefault("needs", [[] for _ in p.get("plan", [])])
    p.setdefault("plan_confirmed", True)      # plans made before confirmation existed were already in use
    p.setdefault("probe", None)
    p.setdefault("why", {})
    p.setdefault("sources", [])
    p.setdefault("practice", [])
    p.setdefault("practiced", {})
    return p


def load(subject: str) -> dict:
    path = os.path.join(subject_dir(subject), "progress.json")
    if not os.path.exists(path):
        raise TeachError("no subject %r yet in %s (start it with: teach.py start %r)" % (subject, home(), subject))
    with open(path, encoding="utf-8") as f:
        return defaults(json.load(f))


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


def has(items: list, concept: str) -> bool:
    return norm(concept) in {norm(c) for c in items}


def without(items: list, drop: list) -> list:
    gone = {norm(c) for c in drop}
    return [c for c in items if norm(c) not in gone]


def norm_question(q: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", q.lower()))


# ---------------------------------------------------------------- lesson checks

def headings(text: str) -> list:
    return [m.group(1).strip() for m in re.finditer(r"^##\s+(.+)$", text, re.M)]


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
    heads = [h.lower() for h in headings(text)]
    pred = [i for i, h in enumerate(heads) if re.match(r"predict\b", h)]
    if not pred:
        problems.append("the lesson has no '## Predict' section: one question they guess at before the idea "
                        "is taught")
    else:
        before = [h for h in heads[:pred[0]] if not re.match(r"review\b", h)]
        if before:
            problems.append("'## Predict' must come before the teaching (only '## Review' may come first); "
                            "found before it: " + ", ".join(before))
        if "?" not in (section(text, "predict") or ""):
            problems.append("the '## Predict' section has no question in it")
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


# ---------------------------------------------------------------- the plan

def parse_plan(text: str, done: list, knows: list) -> tuple:
    """'a; b <- a; c <- 1, b' -> (topics, needs). `done` are topics already taught, kept in front.
    A prerequisite is an earlier topic, by name or by its number counted from the first topic."""
    topics, raw = list(done), [[] for _ in done]
    for item in [t.strip() for t in text.split(";") if t.strip()]:
        name, _, req = item.partition("<-")
        name = name.strip()
        if not name:
            raise TeachError("a plan item has no topic: %r" % item)
        if has(topics, name):
            raise TeachError("%r is in the plan twice" % name)
        topics.append(name)
        raw.append([r.strip() for r in req.split(",") if r.strip()])
    new = topics[len(done):]
    if not new:
        raise TeachError("the plan has no topics left to teach")
    known = [t for t in new if has(knows, t)]
    if known:
        raise TeachError("the probe showed they already know: %s; leave it out of the plan" % ", ".join(known))
    needs = []
    for i, reqs in enumerate(raw):
        idx = []
        for r in reqs:
            if r.isdigit():
                j = int(r) - 1
                if not 0 <= j < len(topics):
                    raise TeachError("%r needs topic %s, but the plan has %d topics" % (topics[i], r, len(topics)))
            else:
                hits = [k for k, t in enumerate(topics) if norm(t) == norm(r)]
                if not hits:
                    raise TeachError("%r needs %r, which is not in the plan" % (topics[i], r))
                j = hits[0]
            if j >= i:
                raise TeachError("%r needs %r, which comes later in the plan; put what is needed first"
                                 % (topics[i], topics[j]))
            if j not in idx:
                idx.append(j)
        needs.append(idx)
    return topics, needs


def plan_lines(p: dict) -> list:
    out = []
    for i, t in enumerate(p["plan"]):
        reqs = p["needs"][i] if i < len(p["needs"]) else []
        after = " (needs %s)" % ", ".join(str(j + 1) for j in reqs) if reqs else ""
        out.append("%s%d. %s%s" % ("[done] " if i < len(p["lessons"]) else "", i + 1, t, after))
    return out


# ---------------------------------------------------------------- commands

def cmd_start(a) -> None:
    if a.plan:
        raise TeachError("the plan comes after finding out what they know: start without --plan, ask the probe "
                         "questions, record them with 'teach.py probe', then 'teach.py plan'")
    sources = []
    for path in a.from_notes or []:
        full = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(full):
            raise TeachError("no notes file at %s (find notes with: teach.py notes <words>)" % path)
        sources.append(full)
    slug = slugify(a.subject)
    path = os.path.join(home(), slug, "progress.json")
    if os.path.exists(path):
        p = load(a.subject)
        added = [s for s in sources if s not in p["sources"]]
        if added:
            p["sources"] += added
            save(p)
            print("Added %d notes file(s) to teach from." % len(added))
        print("Already learning %s; picking up where you stopped." % p["subject"])
        print_status(p)
        return
    p = defaults({"subject": a.subject, "slug": slug, "goal": a.goal or "", "created": now(), "updated": now(),
                  "plan": [], "lessons": [], "stuck": [], "review": [], "cheatsheets": [], "stopped": None,
                  "plan_confirmed": False, "sources": sources})
    for sub in ("lessons", "cheatsheets"):
        os.makedirs(os.path.join(home(), slug, sub), exist_ok=True)
    save(p)
    print("Started %s in %s" % (a.subject, os.path.join(home(), slug)))
    print("Next: ask %d to %d questions that show what they already know, then record them with "
          "'teach.py probe'." % (PROBE_MIN, 4))
    print_status(p)


def cmd_probe(a) -> None:
    p = load(a.subject)
    if not PROBE_MIN <= a.asked <= PROBE_MAX:
        raise TeachError("a probe is %d to %d questions; got --asked %d" % (PROBE_MIN, PROBE_MAX, a.asked))
    knows, edge = a.knows or [], a.edge or []
    if not knows and not edge:
        raise TeachError("record what the answers showed: --knows for what they reasoned through, "
                         "--edge for where their reasoning ran out")
    both = [c for c in knows if has(edge, c)]
    if both:
        raise TeachError("in both --knows and --edge: " + ", ".join(both))
    p["probe"] = {"date": now(), "asked": a.asked, "knows": knows, "edge": edge, "skipped": None}
    save(p)
    print("Recorded the probe: knows %s; edge at %s." % (", ".join(knows) or "nothing yet",
                                                          ", ".join(edge) or "nothing found"))
    if not p["lessons"]:
        print("Next: a plan from the edge to the goal, what is needed first: teach.py plan --plan \"...\"")


def cmd_plan(a) -> None:
    p = load(a.subject)
    if a.plan:
        if not p["probe"]:
            if not a.no_probe:
                raise TeachError("find out what they know first: ask %d to 4 questions and record them with "
                                 "'teach.py probe', or give --no-probe \"<why>\"" % PROBE_MIN)
            p["probe"] = {"date": now(), "asked": 0, "knows": [], "edge": [], "skipped": a.no_probe}
        k = len(p["lessons"])
        done = p["plan"][:k] if len(p["plan"]) >= k else [l["title"] for l in p["lessons"]]
        p["plan"], p["needs"] = parse_plan(a.plan, done, p["probe"]["knows"])
        if not p["lessons"]:
            p["plan_confirmed"] = bool(a.confirm)
        save(p)
        print("Plan saved:" if p["lessons"] else "Plan drafted:")
        for line in plan_lines(p):
            print("  " + line)
        if not p["plan_confirmed"]:
            print("Show them this plan and why it goes in this order. On their yes: teach.py plan %r --confirm"
                  % p["subject"])
        return
    if a.confirm:
        if not p["plan"]:
            raise TeachError("there is no plan to confirm yet")
        p["plan_confirmed"] = True
        save(p)
        print("Plan confirmed. Next: lesson %d: %s" % (next_lesson_number(p), next_topic(p)))
        return
    raise TeachError("give --plan \"...\" to set the plan, or --confirm after they said yes to it")


def cmd_list(a) -> None:
    root = home()
    names = sorted(n for n in os.listdir(root) if os.path.exists(os.path.join(root, n, "progress.json"))) \
        if os.path.isdir(root) else []
    if not names:
        print("No subjects yet in %s" % root)
        return
    for n in names:
        with open(os.path.join(root, n, "progress.json"), encoding="utf-8") as f:
            p = defaults(json.load(f))
        print("%s: %d lessons, %d practice sessions, %d to review, updated %s" % (
            p["subject"], len(p["lessons"]), len(p["practice"]), len(p["review"]), p["updated"][:10]))


def next_lesson_number(p: dict) -> int:
    return len(p["lessons"]) + 1


def next_topic(p: dict) -> str:
    n = next_lesson_number(p)
    return p["plan"][n - 1] if n <= len(p["plan"]) else ""


def review_lines(p: dict) -> list:
    return ["%s (%s)" % (c, WHY.get(p["why"].get(norm(c), "missed"), "missed")) for c in p["review"]]


def open_practice(p: dict):
    return p["practice"][-1] if p["practice"] and not p["practice"][-1].get("ended") else None


def print_status(p: dict) -> None:
    d = os.path.join(home(), p["slug"])
    print("Subject: %s" % p["subject"] + (" (goal: %s)" % p["goal"] if p["goal"] else ""))
    pr = p["probe"]
    if pr and pr.get("skipped"):
        print("Probe: skipped (%s)" % pr["skipped"])
    elif pr:
        print("Probe (%d questions): knows %s; edge at %s" % (pr["asked"], ", ".join(pr["knows"]) or "-",
                                                             ", ".join(pr["edge"]) or "-"))
    if p["sources"]:
        print("Teaching from notes: " + ", ".join(p["sources"]))
    if p["lessons"]:
        last = p["lessons"][-1]
        quiz = "quiz done" if last.get("quiz") else "quiz not taken yet"
        print("Last lesson: %d. %s (%s, %s) - %s" % (last["n"], last["title"], last["date"][:10], quiz,
                                                     os.path.join(d, last["file"])))
    else:
        print("No lessons yet.")
    if p["practice"]:
        print("Practice sessions: %d" % len(p["practice"]))
    if p.get("stopped"):
        print("Where you stopped: %s (%s)" % (p["stopped"]["note"], p["stopped"]["date"][:10]))
    print("Next: " + next_step(p))
    if p["review"]:
        print("To review: " + "; ".join(review_lines(p)))
    if p["stuck"]:
        print("What stuck: " + ", ".join(p["stuck"]))
    if p["plan"]:
        print("Plan%s: %s" % ("" if p["plan_confirmed"] else " (not confirmed yet)", "; ".join(plan_lines(p))))
    if p["cheatsheets"]:
        print("Cheat sheets: " + ", ".join(os.path.join(d, c) for c in p["cheatsheets"]))


def next_step(p: dict) -> str:
    if open_practice(p):
        return "carry on with the practice session, or end it with: teach.py practice end"
    if p["lessons"] and not p["lessons"][-1].get("quiz"):
        return "take the quiz at the end of lesson %d." % p["lessons"][-1]["n"]
    if not p["probe"]:
        return "find out what they already know (teach.py probe)."
    if not p["plan"]:
        return "write the plan (teach.py plan)."
    if not p["plan_confirmed"]:
        return "show them the plan and get a yes (teach.py plan --confirm)."
    topic = next_topic(p)
    return "lesson %d%s" % (next_lesson_number(p), ": " + topic if topic else " (pick the next topic)")


def cmd_status(a) -> None:
    print_status(load(a.subject))


def cmd_lesson(a) -> None:
    p = load(a.subject)
    if open_practice(p):
        raise TeachError("a practice session is open; end it first with: teach.py practice end")
    if p["lessons"] and not p["lessons"][-1].get("quiz"):
        raise TeachError("lesson %d's quiz has not been recorded yet; record it with: teach.py quiz" %
                         p["lessons"][-1]["n"])
    if not p["lessons"]:
        if not p["probe"]:
            raise TeachError("find out what they know before the first lesson: teach.py probe")
        if not p["plan"]:
            raise TeachError("write the plan before the first lesson: teach.py plan")
        if not p["plan_confirmed"]:
            raise TeachError("show them the plan and get a yes first, then: teach.py plan %r --confirm"
                             % p["subject"])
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


def mark(p: dict, right: list, review: dict) -> None:
    """right: concepts that stuck. review: {concept: why} for the ones to go back over."""
    p["stuck"] = without(p["stuck"], list(review))
    for c in right:
        if not has(p["stuck"], c):
            p["stuck"].append(c)
    p["review"] = without(p["review"], right)
    for c in right:
        p["why"].pop(norm(c), None)
    for c, why in review.items():
        if not has(p["review"], c):
            p["review"].append(c)
        p["why"][norm(c)] = why


def cmd_quiz(a) -> None:
    p = load(a.subject)
    if not p["lessons"]:
        raise TeachError("no lesson yet to record a quiz for")
    last = p["lessons"][-1]
    if last.get("quiz"):
        raise TeachError("lesson %d's quiz is already recorded" % last["n"])
    groups = {"right": a.right or [], "shaky": a.shaky or [], "missed": a.missed or [],
              "sure-wrong": a.sure_wrong or [], "dont-know": a.dont_know or []}
    total = sum(len(v) for v in groups.values())
    if not QUIZ_MIN <= total <= QUIZ_MAX:
        raise TeachError("a quiz has %d or %d questions; got %d answers" % (QUIZ_MIN, QUIZ_MAX, total))
    if last.get("questions") and total != len(last["questions"]):
        raise TeachError("lesson %d asked %d questions; got %d answers" % (last["n"], len(last["questions"]), total))
    seen = {}
    for g, cs in groups.items():
        for c in cs:
            if norm(c) in seen and seen[norm(c)] != g:
                raise TeachError("%r is in both --%s and --%s; give each question its own concept"
                                 % (c, seen[norm(c)], g))
            seen[norm(c)] = g
    last["quiz"] = dict({"date": now()}, **groups)
    review = {}
    for g in ("shaky", "missed", "sure-wrong", "dont-know"):
        for c in groups[g]:
            review[c] = g
    mark(p, groups["right"], review)
    p["stopped"] = {"lesson": last["n"], "note": "finished lesson %d (%s): %d of %d right%s" %
                    (last["n"], last["title"], len(groups["right"]), total,
                     ", %d of them unsure" % len(groups["shaky"]) if groups["shaky"] else ""),
                    "date": now()}
    save(p)
    print("Lesson %d quiz: %d of %d right and sure." % (last["n"], len(groups["right"]), total))
    if groups["sure-wrong"]:
        print("Sure but wrong (likely a wrong idea, not a gap): " + ", ".join(groups["sure-wrong"]))
    if p["review"]:
        print("The next lesson starts by reviewing: " + "; ".join(review_lines(p)))


def cmd_next(a) -> None:
    p = load(a.subject)
    if open_practice(p) or (p["lessons"] and not p["lessons"][-1].get("quiz")) or not p["plan_confirmed"] \
            or not p["probe"] or not p["plan"]:
        print("Next: " + next_step(p))
        return
    i = len(p["lessons"])
    topic = next_topic(p)
    print("Next lesson: %d%s" % (i + 1, ": " + topic if topic else " (pick the next topic)"))
    if topic and i < len(p["needs"]) and p["needs"][i]:
        print("It builds on: " + ", ".join(p["plan"][j] for j in p["needs"][i]))
    if p["review"]:
        print("It must open with '## Review' covering: " + "; ".join(review_lines(p)))
    print("Then '## Predict': one question they guess at before the idea is taught.")
    print("It must end with '## Quiz' of %d or %d numbered questions." % (QUIZ_MIN, QUIZ_MAX))
    if p["sources"]:
        print("Teach from the notes: " + ", ".join(p["sources"]))


# ---------------------------------------------------------------- practice

def material(p: dict) -> list:
    return list(p["review"]) + [c for c in p["stuck"] if not has(p["review"], c)]


def practice_order(p: dict) -> list:
    """Weakest first: wrong ideas, then misses and gaps, then unsure, then what stuck, least recently practised."""
    rank = {"sure-wrong": 0, "missed": 1, "dont-know": 1, "practice-missed": 1, "practice-hints": 2,
            "shaky": 2, "practice-shaky": 2}
    rev = sorted(p["review"], key=lambda c: rank.get(p["why"].get(norm(c), "missed"), 1))
    stuck = sorted([c for c in p["stuck"] if not has(p["review"], c)],
                   key=lambda c: p["practiced"].get(norm(c), ""))
    return rev + stuck


def asked_before(p: dict) -> set:
    qs = set()
    for l in p["lessons"]:
        qs.update(norm_question(q) for q in l.get("questions", []))
    for s in p["practice"]:
        qs.update(norm_question(i["question"]) for i in s["items"])
    return qs


def pending_retests(s: dict) -> list:
    """Concepts missed, unsure or hint-heavy in this session with no clean answer later in it."""
    pending = []
    items = s["items"]
    for k, it in enumerate(items):
        if it["result"] == "right" and it["hints"] < HINT_HEAVY:
            continue
        for c in it["concepts"]:
            later = any(has(j["concepts"], c) and j["result"] == "right" and j["hints"] < HINT_HEAVY
                        for j in items[k + 1:])
            if not later and not has(pending, c):
                pending.append(c)
    return pending


def cmd_practice(a) -> None:
    p = load(a.subject)
    s = open_practice(p)
    if a.action == "start":
        if s:
            raise TeachError("practice session %d is already open; carry on or end it" % s["n"])
        if p["lessons"] and not p["lessons"][-1].get("quiz"):
            raise TeachError("record lesson %d's quiz first" % p["lessons"][-1]["n"])
        mat = material(p)
        if len(mat) < 2:
            raise TeachError("practice mixes at least two concepts from past lessons; only %d so far" % len(mat))
        p["practice"].append({"n": len(p["practice"]) + 1, "started": now(), "ended": None, "items": [],
                              "unfinished": False})
        p["stopped"] = {"lesson": len(p["lessons"]), "note": "in practice session %d" % len(p["practice"]),
                        "date": now()}
        save(p)
        print("Practice session %d started." % len(p["practice"]))
        print("Targets, weakest first: " + "; ".join(practice_order(p)))
        print("Rules: mix the targets (never the same one twice in a row), new wording every time, "
              "hints one rung at a time, retest every miss in a new form before ending.")
        return
    if not s:
        raise TeachError("no practice session is open; start one with: teach.py practice start")
    if a.action == "log":
        if not a.concept or not a.question or a.result is None or a.hints is None:
            raise TeachError("practice log needs --concept, --question, --result and --hints")
        mat = material(p)
        outside = [c for c in a.concept if not has(mat, c)]
        if outside:
            raise TeachError("not from past lessons: %s. Practice uses only what was taught: %s"
                             % (", ".join(outside), "; ".join(mat)))
        if not 0 <= a.hints <= HINT_MAX:
            raise TeachError("--hints is the highest rung used, 0 to %d" % HINT_MAX)
        if s["items"] and norm(s["items"][-1]["concepts"][0]) == norm(a.concept[0]):
            raise TeachError("%r was the target of the last problem too; switch to another target first"
                             % a.concept[0])
        if norm_question(a.question) in asked_before(p):
            raise TeachError("that question was asked before; pose it in new wording or a new situation")
        s["items"].append({"concepts": a.concept, "question": a.question, "result": a.result,
                           "hints": a.hints, "date": now()})
        save(p)
        left = pending_retests(s)
        print("Logged problem %d (%s, %s, %d hint rung%s)." % (len(s["items"]), ", ".join(a.concept), a.result,
                                                               a.hints, "" if a.hints == 1 else "s"))
        if a.hints >= HINT_HEAVY:
            print("That needed %d rungs: make the next one on this target easier." % a.hints)
        if left:
            print("To retest in a new form before ending: " + ", ".join(left))
        return
    # end
    left = pending_retests(s)
    if left and not a.unfinished:
        raise TeachError("retest these in a new form before ending (or --unfinished if they are stopping): "
                         + ", ".join(left))
    if not s["items"] and not a.unfinished:
        raise TeachError("no problems logged in this session; log some, or end it with --unfinished")
    last = {}
    for it in s["items"]:
        for c in it["concepts"]:
            last[norm(c)] = (c, it)
    right, review = [], {}
    for c, it in last.values():
        if it["result"] == "right" and it["hints"] < HINT_HEAVY:
            right.append(c)
        elif it["result"] == "missed":
            review[c] = "practice-missed"
        elif it["result"] == "shaky":
            review[c] = "practice-shaky"
        else:
            review[c] = "practice-hints"
        p["practiced"][norm(c)] = now()
    mark(p, right, review)
    s["ended"], s["unfinished"] = now(), bool(left)
    p["stopped"] = {"lesson": len(p["lessons"]), "note": "finished practice session %d: %d problems%s"
                    % (s["n"], len(s["items"]), ", stopped before retesting " + ", ".join(left) if left else ""),
                    "date": now()}
    save(p)
    print("Practice session %d ended: %d problems." % (s["n"], len(s["items"])))
    if right:
        print("Held up: " + ", ".join(right))
    if review:
        print("To review: " + "; ".join("%s (%s)" % (c, WHY[w]) for c, w in review.items()))


# ---------------------------------------------------------------- the rest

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


def frontmatter(text: str) -> dict:
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    out = {}
    for line in (m.group(1).splitlines() if m else []):
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip()
    return out


def cmd_notes(a) -> None:
    d = os.path.join(library(), "notes")
    files = sorted(f for f in os.listdir(d) if f.endswith(".md")) if os.path.isdir(d) else []
    if not files:
        print("No notes in %s (the listen, read and watch skills save notes there)." % d)
        return
    words = [w.lower() for w in a.words or []]
    hits = []
    for f in files:
        text = read_file(os.path.join(d, f))
        fm = frontmatter(text)
        low = text.lower()
        score = sum(low.count(w) for w in words) + 5 * sum(w in (fm.get("title", "") + fm.get("topics", "")).lower()
                                                           for w in words)
        if words and not score:
            continue
        hits.append((score, f, fm))
    if not hits:
        print("No notes in %s mention %s." % (d, " ".join(a.words)))
        return
    for _, f, fm in sorted(hits, key=lambda h: -h[0])[:20]:
        print("%s\n    %s%s" % (os.path.join(d, f), fm.get("title", f),
                                 " - " + fm["one_line"] if fm.get("one_line") else ""))


def cmd_stop(a) -> None:
    p = load(a.subject)
    n = p["lessons"][-1]["n"] if p["lessons"] else 0
    p["stopped"] = {"lesson": n, "note": a.note, "date": now()}
    save(p)
    print("Noted where you stopped: %s" % a.note)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Keep a learner's lessons, cheat sheets, practice and progress.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("subject"); s.add_argument("--goal")
    s.add_argument("--plan", help=argparse.SUPPRESS); s.add_argument("--from-notes", nargs="+")
    s = sub.add_parser("probe"); s.add_argument("subject"); s.add_argument("--asked", type=int, required=True)
    s.add_argument("--knows", nargs="*", default=[]); s.add_argument("--edge", nargs="*", default=[])
    s = sub.add_parser("plan"); s.add_argument("subject"); s.add_argument("--plan")
    s.add_argument("--no-probe"); s.add_argument("--confirm", action="store_true")
    sub.add_parser("list")
    for name in ("status", "next"):
        sub.add_parser(name).add_argument("subject")
    s = sub.add_parser("lesson"); s.add_argument("subject"); s.add_argument("--title", required=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("quiz"); s.add_argument("subject")
    for g in ("right", "shaky", "missed", "sure-wrong", "dont-know"):
        s.add_argument("--" + g, nargs="*", default=[])
    s = sub.add_parser("practice"); s.add_argument("action", choices=("start", "log", "end"))
    s.add_argument("subject"); s.add_argument("--concept", nargs="+"); s.add_argument("--question")
    s.add_argument("--result", choices=RESULTS); s.add_argument("--hints", type=int)
    s.add_argument("--unfinished", action="store_true")
    s = sub.add_parser("cheatsheet"); s.add_argument("subject"); s.add_argument("--title", required=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("notes"); s.add_argument("words", nargs="*")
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
