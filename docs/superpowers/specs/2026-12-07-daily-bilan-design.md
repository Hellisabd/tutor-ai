# Daily review with the subject ("correcteur") — design

Brainstormed with Helli in the project thread (2026-12-03 to 2026-12-07). The decisions marked (Helli) are his. The others are my calls, to check.

## Intent and why
Students drift from what the project asks without noticing. An unseen omission is a blind spot; a deliberate one is a learning choice. So once a day, a **correcteur** that has the subject (and only it) makes the student reflect on what they did against **their own goal**, their code and the subject. It works through Socratic questions and never gives answers.

## Golden rules (Helli)
- **The AI never sets the goal.** The student says, at the start of the review, what their goal of the day was.
- The correcteur **only judges whether what the student says is consistent** with their code and the subject. It asks "how did you get to volumes?", "which part of the subject needs them?". It never says "that's wrong", never "the subject asks X", and never gives code or a solution.
- A real **multi-turn exchange, led by the correcteur** from the inconsistencies it noted.
- The review turns are **not counted in the prompt quota**.

## Goals / non-goals / anti-goals
- Goals: one review a day; the subject seen only by the correcteur; a written trace in the student's words.
- Non-goals: no morning goal (Helli: removed), no grade or verdict, nothing blocked by the review.
- Anti-goals (failure even if it works):
  - the subject leaks into the main conversation, or the correcteur quotes it;
  - the correcteur hints at the solution;
  - the AI proposes a goal;
  - the free review turns become a way to get free help.

## Decisions (Helli)
- **Subject PDF given at `/tutor:on`.** No subject means no review (option B).
- **When**: from a review hour set at setup (**default 16:00**), the student's **first prompt** after it opens the review. A review missed on a day is proposed at the **first prompt of the next day**. The review **can be skipped**, and the skip is journaled.
- **End**: when the correcteur has no inconsistency left, or when the student says stop. There is no verdict. A short summary in the student's words is validated by them and stored in `~/.tutor/` (outside the repo, without quoting the subject). The next review starts from the questions left open.
- **What the correcteur sees**: the subject, the code changed since the last review (commits and uncommitted work; the first review compares with the `tutor-start` tag), `TUTOR.md`, the student's **prompts of the day (full text)**, what the student says in the review, and the open questions of the previous review.
- **Mechanics (approach 1)**: a **fresh correcteur at each turn**. Each student answer is appended to the review file. Claude runs the correcteur subagent, which re-reads everything and returns its next question. It is robust to `/clear`, compaction and closed sessions.

## Approaches considered (mechanics)
1. **Chosen**: a fresh correcteur subagent per turn, with the review thread in a file.
2. One correcteur resumed with `SendMessage`. Cheaper, but the thread is lost on `/clear`, compaction or closing, and resuming is not available everywhere.

## Design (my calls)
- **Subject storage**: `tutor.py subject --set <path>` copies the PDF to `~/.tutor/<id>/subject.pdf`. Only a PDF is accepted, and only one. `/tutor:config` can replace it. The PDF is local to the computer: on another computer, `/tutor:on` asks for it again.
- **Isolation, enforced by the hooks**:
  - PreToolUse denies Read of `subject.pdf` unless `agent_type == "tutor:correcteur"`, as the hook input carries `agent_id`/`agent_type` inside a subagent.
  - Every other PDF read stays refused, as today.
  - A Bash command naming the subject path is refused for everyone.
  - Each subject read is journaled. If `agent_type` turns out to be missing in practice, reads are denied to everyone and the review is turned off, with a message (fail closed).
- **Correcteur agent**: `agents/correcteur.md` in the plugin, named `tutor:correcteur`, with tools Read and Bash restricted to `run.sh bilan --context`.
  - Input: `run.sh bilan --context` prints the diff since the last review, TUTOR.md, the prompts of the day and the review thread so far. The subject is read from its path.
  - Output, strict: either `QUESTION: <one or two questions>`, or `DONE` followed by `OPEN: <questions left open>`. Its rules: never quote the subject, never give code, never name a missing feature directly (ask instead), never propose a goal, stay on the student's goal.
- **Review state** in `~/.tutor/<id>/bilans/YYYY-MM-DD.json`: status (`open`, `done`, `skipped`), goal, thread turns, open questions, summary, and the commit recorded at the end. That commit is the base of the next diff, built in a temporary index like the start tag, local only.
- **Hook flow**:
  - **Opening**: on the first non-`/tutor:*` prompt after the review hour, with a subject, no review today, no running test and the test of the day not pending, the prompt is refused and not counted. The message is: "Daily review: what was your goal today? (or say 'skip')".
  - **While the review is open**: every prompt is a review turn. It is free, appended to the thread through `run.sh bilan --answer`, and Claude is told to only relay to the correcteur and show its question. It must answer nothing else.
  - **Closing**: "skip" closes it as skipped. "stop", or a `DONE` from the correcteur, makes Claude write the summary from the student's words and ask for validation, then `run.sh bilan --save`.
  - **Priority**: the rewrite test comes before the review. A review open when the test hour comes stays open; the test starts after it.
  - **Catch-up**: at the first prompt of a day, if the previous day of activity has no review and had a subject, the review of that day is opened. The diff is still "since the last review".
- **Free-turn guard**: during an open review, Claude must not help on the code. The correcteur's rules say so too, and the turns are journaled as `bilan_turn` with their text.
- **Prompts of the day**: the hook stores the full text of each counted prompt in `~/.tutor/<id>/prompts/YYYY-MM-DD.jsonl`. Review turns are not stored there.
- **Status**: `/tutor:status` and the status line show "review at 16:00", "review open" or "review done/skipped". Without a subject, they show "no review (no subject: /tutor:config)".
- **Setup**:
  - `/tutor:on` asks for the subject PDF path, with the option "no subject" (then there is no review).
  - The review hour is a setting (`--bilan-hour`, default 16).
  - `/tutor:config` can change both.
- Docs: README section "Daily review", rules.md (no subject in the main conversation), version 0.7.0.

## Builder-check answers (Helli, 2026-12-07)
1. **Review never finished**: it closes itself at midnight as `abandoned` (journaled). The student can say "later" to push it back: it reopens at the first prompt one hour later or more. It never blocks the day.
2. **AI blocked** (quota used up, failed test, deadline passed): the review still opens and runs. The correcteur only asks questions, so it does not get around the block.
3. **Catch-up and today's review both due**: only today's runs; yesterday's is journaled as `missed`.
4. **Parts of the subject never raised**: first only an open question ("what else does the subject ask that you haven't started?"). If the exchange goes in circles for 3 student turns, the correcteur may point more precisely, such as "reread page N of the subject", still without quoting it or giving the solution.

## Left to the builder
Exact wording of the correcteur prompt and messages; the layout of `--context`; the size cap of the diff and the prompts passed to the correcteur (truncate the oldest, and say so).

## Changes after the first release (Helli, 2026-12-07 evening)
- **No way out**: `skip`, `later` and `stop` are removed. Every message goes to the review until the correcteur's `DONE` and the validated summary. The only way out is `/tutor:off`; the review comes back with `/tutor:on` on the same review day. `/tutor:*` commands still work.
- **The review day ends at 04:00**, not midnight: a review can go on after midnight; one still open at 04:00 is `abandoned` and announced at the next counted prompt.
- **Absent days**: no review, and no catch-up for them.
- Kept as is: Bash on `~/.tutor` refused, full prompts kept, `bilan --save` by hand possible (journaled).
