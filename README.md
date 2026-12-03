# Teach

**Your own tutor for anything you want to learn.** Tell it what you are trying to learn. It
finds out where you are, writes the lessons, quizzes you, runs practice sessions, builds you
cheat sheets, and keeps track of where you stopped, so the next session picks up right there.

## 1. Install it

**Claude Code.** Open your computer's terminal and run these two commands, one at a time:

```bash
claude plugin marketplace add psabbagh/teach-skill
```

```bash
claude plugin install teach@teach-skill
```

You can also type the same two lines inside Claude Code, starting with `/plugin` instead of
`claude plugin`.

**Codex.** In your terminal:

```bash
codex plugin marketplace add psabbagh/teach-skill
```

```bash
codex plugin add teach@teach-skill
```

Then start a new Claude Code or Codex session so it picks up the skill.

## 2. Paste this first

```text
Teach me SQL. I know Excel but have never written a query. I have 15 minutes a day.
```

Next time, just ask *Where were we?*

## What happens

1. It asks what you want to be able to do and how long you have, then 2 to 4 short questions,
   one at a time, that show how you think about the subject. It doesn't ask what you know:
   people misjudge that.
2. It plans 4 to 8 lessons from where your answers ran out to your goal, each one after the
   ideas it builds on, and shows you the plan with why it goes in that order. Nothing starts
   until you say yes.
3. Each lesson opens with a question to guess at before the idea is taught, then teaches one
   idea with a worked example and ends with a quiz of 3 or 4 questions.
4. You answer and say how sure you were. A lucky guess, a confident wrong answer and an
   "I don't know" are kept apart, and all of them open the next lesson, explained a new way.
   A script refuses a lesson that skips that review, has no guess up front or has no quiz.
5. Ask to practise, or it offers every two or three lessons: mixed problems on what you
   learned, never two in a row on the same idea, hints one small step at a time, and a
   retest of everything you missed before the session ends.
6. If you use [listen](https://github.com/psabbagh/listen-skill),
   [read](https://github.com/psabbagh/read-skill) or
   [watch](https://github.com/psabbagh/watch-skill), it can teach you from the notes they
   saved: *Teach me what I read about habits.*
7. Cheat sheets fit on one page: the rules, a tiny example each, the traps.
8. Everything is saved in `~/learning-library/teach/<subject>/`: the lessons, the cheat sheets,
   and `progress.json` with where you stopped, what stuck and what to review. Set `TEACH_HOME`
   to keep it somewhere else.

## Works in

| Where | Status |
|---|---|
| Claude Code | Tested on 1.1, installed from this repo: the opening questions, a plan it waited on until the learner said yes, a lesson that opened with a guess, quiz answers sorted by how sure the learner was, then a new session that picked up where they stopped and ran a mixed practice round, retesting a miss before it ended |
| Codex | Tested on 1.1, installed from this repo: started from a saved notes file, asked its questions, waited for a yes to the plan, opened the lesson with a guess and sorted the quiz by how sure the learner was, then a new session that picked up and ran a practice round with a hint and a retest |
| Claude apps | Not tested yet |
| ChatGPT | Not tested yet |

## What it needs

- Claude Code (a paid Claude plan) or Codex (a ChatGPT plan that includes it).
- Python 3.9 or later. Nothing else to install.
- No API keys and no accounts. Your lessons stay on your computer.

## Uninstall

```bash
claude plugin uninstall teach@teach-skill
```

```bash
codex plugin remove teach@teach-skill
```

## For developers

The skill is in [`skills/teach/`](skills/teach/). Tests use only the standard library:

```bash
python3 -m unittest discover -s skills/teach/tests
```

```bash
python3 -m unittest discover -s tests
```

## License

MIT. See [LICENSE](LICENSE).
