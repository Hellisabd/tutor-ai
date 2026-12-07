# Daily review (correcteur) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Once a day, a `tutor:correcteur` subagent that alone can read the subject PDF leads a Socratic, quota-free review of the student's own goal against their code and the subject.

**Architecture:** A new module `tutor/bilan.py` holds the subject copy, the review files and the context given to the correcteur. The UserPromptSubmit hook opens the review and turns every prompt of an open review into a free turn. Claude then runs a fresh `tutor:correcteur` agent, which reads everything with `run.sh bilan --context` and records its own question. The PreToolUse hook lets only that agent read the subject.

**Tech Stack:** Python 3.9+ stdlib, git CLI, Claude Code hooks and plugin agents, unittest.

**Spec:** `docs/superpowers/specs/2026-12-07-daily-bilan-design.md`

## Global Constraints

- Code, plugin texts and README in English. README updated in the same PR. `tutor/VERSION` → `0.7.0`. No `version` in `.claude-plugin/plugin.json`.
- No subject → no review, ever.
- Review hour default **16** (`bilan_hour`, 0 to 23).
- Review turns are never counted in the quota, and open even when the AI is blocked (quota, failed test, deadline).
- The rewrite test has priority: no review opens while a test is running or under review, and no test starts while a review is open.
- The subject is never readable outside `agent_type == "tutor:correcteur"` (fail closed).
- Review state lives in `~/.tutor/<id>/bilans/YYYY-MM-DD.json` (local, never in the repo).
- Every hook path stays wrapped: an exception in review code must never break a prompt.

## Review Focus

1. The student never answers and closes Claude: the next day the review is `abandoned`, and nothing keeps taking prompts (test `test_open_review_abandoned_next_day`).
2. A prompt that is a plugin command (`/tutor:status`) during an open review goes through untouched (test `test_plugin_command_during_review`).
3. The status line autostart at the test hour while a review is open does not start the test (test `test_quota_autostart_waits_for_review`).
4. A `pdftotext ~/.tutor/<id>/subject.pdf` Bash command in the main conversation is denied (test `test_bash_naming_subject_denied`).
5. A damaged review file (invalid JSON) is treated as absent for reads and is never overwritten into a broken state: `load` returns None and `due` does not reopen a review that day (test `test_damaged_review_file`).

---

### Task 1: Subject storage and `bilan_hour` setting

**Files:**
- Create: `tutor/bilan.py`
- Modify: `tutor/state.py` (DEFAULTS `bilan_hour: 16`, LIMITS `bilan_hour: (0, 23)`)
- Modify: `scripts/tutor.py` (`subject` command, `--bilan-hour` flag, `_describe` lines)
- Test: `tests/test_bilan.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `bilan.subject_path(project) -> Path` (`state._project_dir(project)/"subject.pdf"`), `bilan.has_subject(project) -> bool`, `bilan.set_subject(project, src: Path, today: date) -> str` (message; raises `ValueError` with a message when not a PDF), `bilan.remove_subject(project) -> str`. `set_subject` also writes `subject_since` (ISO date) to `subject.json`; `bilan.subject_since(project) -> date | None`.

- [ ] Step 1: tests in `tests/test_bilan.py`: `test_set_subject_copies_pdf` (file starting `%PDF-` copied, `has_subject` True, `subject_since` == today, journal `subject_set`); `test_set_subject_refuses_non_pdf` (a `.txt`, and a `.pdf` without `%PDF-` header → `ValueError`, nothing stored); `test_remove_subject`. In `tests/test_cli.py`: `test_subject_set_and_config_bilan_hour` (`subject --set x.pdf` prints "Subject stored", `config --bilan-hour 17` saved, `config --bilan-hour 24` refused, `config` output has "Daily review: from 17:00" and "Subject: stored").
- [ ] Step 2: run `python3 -m unittest tests.test_bilan tests.test_cli` → FAIL.
- [ ] Step 3: implement. CLI: `subject [--set PATH | --remove]` (no option prints "Subject: stored (since YYYY-MM-DD)" or "Subject: none (no daily review)"); `--bilan-hour` mapped to `bilan_hour` in `_FLAGS`. `_describe` adds `Daily review: from H:00 (subject stored)` or `Daily review: none (no subject: /tutor:config)`.
- [ ] Step 4: run tests → PASS. Commit.

### Task 2: Review files, when a review is due, prompts of the day

**Files:** Modify `tutor/bilan.py`, `tutor/snapshot.py` (`_record(project, message=...)`). Test `tests/test_bilan.py`.

**Interfaces:**
- Produces:
  - `STATUSES = ("open", "later", "closing", "done", "skipped", "abandoned", "missed")`; final = done/skipped/abandoned/missed.
  - `load(project, day: date) -> dict | None` (None if absent or damaged), `save(project, day, data)`.
  - `record_prompt(project, now, text)` → appends `{"ts", "text"}` to `prompts/YYYY-MM-DD.jsonl`.
  - `close_stale(project, now)`: any non-final review whose `opened_at` date is before today → `abandoned`, journal `bilan_abandoned`.
  - `current(project, now) -> date | None`: the day of the review that takes this prompt (status `open` or `closing`, or `later` with `at <= now`; a `later` one past its time becomes `open` again).
  - `due(project, now) -> date | None`: the review to open at this prompt. None without a subject, with the `unsupported` flag, or when `current` is set. Today if `now.hour >= bilan_hour` and no review file for today (a damaged file counts as present). Else the catch-up: the latest day before today, within 7 days, with a readable day file with `prompts > 0`, on or after `subject_since`, and no review file. When today is due and a catch-up was pending, the catch-up day is saved as `missed` (journal `bilan_missed`).
  - `open_review(project, now, day) -> str`: saves `{"status":"open","day","opened_at","goal":None,"turns":[],"previous_open": <open questions of the last done review>}`, journal `bilan_opened`, returns the question: today → `"Daily review: what was your goal today? (or answer 'skip' or 'later')"`; catch-up → `"Daily review of YYYY-MM-DD (missed): what was your goal that day? (or answer 'skip' or 'later')"`.
  - `add_turn(project, day, who: "student"|"correcteur", text)`; the first student turn also sets `goal`.
  - `close(project, now, day, status, summary="", open_questions="")`: for `done`, record `snapshot._record(project, "tutor-ai: project at review")` and `git update-ref refs/tutor/bilan-base <sha>`; save `base` too. Journal `bilan_closed`.
  - `later(project, now, day) -> str`: status `later`, `at = now + 1h`; message "Daily review put off: it comes back at your first prompt after HH:MM."
- [ ] Step 1: tests: `test_not_due_without_subject`, `test_due_after_bilan_hour` (15:59 None, 16:00 today), `test_catch_up_next_morning` (activity yesterday, 09:00 today → yesterday), `test_catch_up_only_after_subject_set`, `test_today_wins_and_yesterday_missed` (17:00, both due → today; yesterday file `missed`), `test_later_comes_back_after_one_hour`, `test_open_review_abandoned_next_day`, `test_damaged_review_file`, `test_record_prompt_full_text`, `test_close_done_records_base` (ref `refs/tutor/bilan-base` exists, `base` saved).
- [ ] Step 2: run → FAIL. Step 3: implement. Step 4: run → PASS. Commit.

### Task 3: Context for the correcteur

**Files:** Modify `tutor/bilan.py`. Test `tests/test_bilan.py`.

**Interfaces:**
- Produces: `context(project, now) -> str`, plain text with these headed parts in order: `# Subject` (the path to Read), `# Review` (day, goal, student turn count, turns in order, `previous open questions`), `# Project context (TUTOR.md)`, `# Prompts of <day>` (from `prompts/<day>.jsonl`), `# Code changed since <base label>` (diff `--stat` then the diff between the base and a fresh `_record` commit; base = `refs/tutor/bilan-base`, else the start tag, else "no base: no diff"). Caps `DIFF_MAX = 30000`, `PROMPTS_MAX = 15000` characters: keep the newest prompts and the start of the diff, and add a line saying what was cut. Returns "No daily review is open." when `current` is None.
- [ ] Step 1: tests `test_context_has_goal_turns_and_prompts`, `test_context_diff_since_start_tag` (a line added after the empty start appears), `test_context_diff_since_last_review` (a line committed before the last `done` is absent, one after is present), `test_context_caps_prompts` (oldest prompts dropped, note present).
- [ ] Step 2–4: FAIL, implement, PASS. Commit.

### Task 4: Correcteur agent and CLI for its turns

**Files:** Create `agents/correcteur.md`. Modify `scripts/tutor.py` (`bilan` command). Test `tests/test_cli.py`, `tests/test_bilan.py`.

**Interfaces:**
- Consumes: Tasks 2–3.
- Produces: `run.sh bilan --context`; `run.sh bilan --question "TEXT"` (adds a correcteur turn); `run.sh bilan --done --open "TEXT"` (status `closing`, saves open questions); `run.sh bilan --save --summary "TEXT" [--open "TEXT"]` (closes `done`). Each prints one line and exits 0; with no current review prints "tutor-ai: no daily review is open." and exits 1.
- Agent frontmatter: `name: correcteur`, `description` (runs one turn of the tutor-ai daily review), `tools: Read, Bash`. Body rules (exact copy is the builder's, these points are fixed):
  - First run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" bilan --context`, then Read the subject path it gives.
  - Never quote or paraphrase the subject, never give code or a solution, never propose a goal, never say "the subject asks X" or "that's wrong".
  - Judge only whether what the student says is consistent with their goal, their code and the subject; ask one or two Socratic questions about the most important inconsistency ("how did you get to…?", "which part of the subject needs…?").
  - Parts never raised: first only an open question ("what else does the subject ask that you haven't started?"). After 3 student turns going in circles, may point to a place ("reread page N / the section on …"), still without quoting.
  - Start from the previous open questions if any.
  - End: record with `run.sh bilan --question "…"` and output exactly `QUESTION: …`; or, when nothing inconsistent is left, `run.sh bilan --done --open "…"` and output `DONE` then `OPEN: …`.
- [ ] Step 1: tests `test_bilan_cli_turns` (question, done, save flow on an opened review; final status `done`, summary saved), `test_bilan_cli_without_review`, `test_correcteur_agent_rules` (file exists, frontmatter name `correcteur`, mentions `bilan --context`, `QUESTION:`, `DONE`, "never quote").
- [ ] Step 2–4: FAIL, implement, PASS. Commit.

### Task 5: Hooks — prompt flow and subject isolation

**Files:** Modify `tutor/hooks.py`, `tutor/rules.md`. Test `tests/test_hooks.py`.

**Interfaces:**
- Consumes: `bilan.close_stale`, `current`, `due`, `open_review`, `add_turn`, `later`, `close`, `record_prompt`, `subject_path`.
- `on_prompt` order, after the plugin-command passthrough:
  1. `bilan.close_stale`. If `bilan.current` is set → `_review_turn(project, now, day, prompt)` (slash commands other than `/tutor:*` are refused there with "Finish the daily review first (or answer 'skip' or 'later')").
  2. `message = _autostart(...)` (unchanged).
  3. Existing first-exchange and time-answer branches (unchanged).
  4. If no test is running or under review and `bilan.due` returns a day → `open_review`, return `{"decision":"block","reason": (student message of autostart + "\n\n" + question).strip()}`. Not counted.
  5. Existing quota flow; after counting, `bilan.record_prompt(project, now, prompt)`.
- `_review_turn`: `skip` → close `skipped`, block with "Daily review skipped." ; `later` → block with `bilan.later(...)`; `stop` → `add_turn`, status `closing`, let through with additionalContext telling Claude to write the summary in the student's words, ask them to validate it, then run `run.sh bilan --save --summary … --open …`; while `closing`, a turn goes through with the same instruction; otherwise `add_turn` and let through with additionalContext: "this is a daily review answer, not counted; do not answer it yourself and do not help on the code: run the Agent tool with subagent_type `tutor:correcteur` and show its QUESTION text as is; on DONE, write the summary…". Journal `bilan_turn` with the text. Never counted, allowed even when `ai_allowed` is False.
- `_autostart` returns "" while `bilan.current` is set (the test waits for the review).
- `on_pre_tool`: compute `subject = bilan.subject_path(project)`, `in_correcteur = data.get("agent_type") == "tutor:correcteur"`.
  - Read of the subject: allowed only when `in_correcteur` and a review is current; journal `subject_read`. Otherwise deny ("the subject is only read by the daily review agent"). If `agent_id` is present and `agent_type` missing: write the `unsupported` flag, journal `bilan_unsupported`, deny.
  - Bash whose command contains `subject.pdf` or the subject's folder path: deny, except in the correcteur for commands matching `run.sh" bilan --(context|question|done)`.
  - In the correcteur, any other Bash is denied.
  - Other PDFs: unchanged.
- `rules.md`: one bullet: during a daily review, only relay to the correcteur; never read or summarise the subject.
- [ ] Step 1: tests in `tests/test_hooks.py`: `test_review_opens_at_first_prompt_after_hour` (block, not counted), `test_review_turn_free_when_quota_used` and `..._when_blocked`, `test_review_skip`, `test_review_later`, `test_review_stop_goes_closing`, `test_no_review_while_test_running`, `test_test_waits_for_open_review`, `test_quota_autostart_waits_for_review`, `test_plugin_command_during_review`, `test_counted_prompt_recorded`, `test_subject_read_only_by_correcteur` (main denied, other agent denied, correcteur allowed only with a current review), `test_subject_read_missing_agent_type_turns_review_off`, `test_bash_naming_subject_denied`, `test_correcteur_bash_limited`.
- [ ] Step 2–4: FAIL, implement, PASS. Commit.

### Task 6: Status, status line, setup commands, docs, version

**Files:** Modify `tutor/bilan.py` (`status_text`), `tutor/indicator.py`, `scripts/tutor.py` (`_cmd_status`), `commands/on.md`, `commands/config.md`, `README.md`, `tutor/VERSION`. Test `tests/test_indicator.py`, `tests/test_cli.py`.

**Interfaces:**
- `bilan.status_text(project, now) -> str`: "no review (no subject: /tutor:config)", "review off (unsupported Claude Code version)", "review at HH:00", "review open", "review put off until HH:MM", "review done", "review skipped", "review missed" (for a catch-up day it says "review of YYYY-MM-DD open").
- Status line: third part when a subject is stored. `/tutor:status`: line "Daily review: …" plus the last summary's open questions if any.
- `on.md`: step 2c asks with AskUserQuestion for the subject PDF ("I have the PDF" → ask the path, run `run.sh subject --set PATH`; "No subject" → say there will be no daily review). Mention the review hour question (16:00 default) in step 2 (second AskUserQuestion call) and pass `--bilan-hour`.
- `config.md`: settings list adds "hour of the daily review" and "subject PDF" (`run.sh subject --set PATH` or `--remove`).
- README: section "Daily review" (purpose, golden rules, when, skip/later, midnight, catch-up, what the correcteur sees, isolation, storage) and Limits (subject local to the computer; Grep/other tools not filtered).
- [ ] Step 1: tests `test_status_text_states`, `test_statusline_shows_review`, `test_status_shows_review_line`.
- [ ] Step 2–4: FAIL, implement, PASS. Run the whole suite `python3 -m unittest discover -s tests`. Commit.
