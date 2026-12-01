# Teach

**Your own tutor for anything you want to learn.** Tell it what you are trying to learn. It
writes the lessons, builds you cheat sheets, and keeps track of where you stopped, so the next
session picks up right there.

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

1. It asks at most three questions (what you want to be able to do, what you know, how long
   you have) and writes a plan of 4 to 8 lessons.
2. Each lesson teaches one idea with a worked example and ends with a quiz of 3 or 4 questions.
3. You answer. What you got wrong opens the next lesson, explained a new way. A script refuses
   a lesson that skips that review or has no quiz.
4. Cheat sheets fit on one page: the rules, a tiny example each, the traps.
5. Everything is saved in `~/learning-library/teach/<subject>/`: the lessons, the cheat sheets,
   and `progress.json` with where you stopped, what stuck and what to review. Set `TEACH_HOME`
   to keep it somewhere else.

## Works in

| Where | Status |
|---|---|
| Claude Code | Tested: a plan, lesson 1 with its quiz, a cheat sheet, then a new session that picked up where the learner stopped and opened lesson 2 with what they missed |
| Codex | Tested: the same two sessions |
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
