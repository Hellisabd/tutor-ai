# Skipped test: new time and bug report (design, short)

Approved by Helli in the project thread on 2026-12-04.

## Intent
A rewrite test that is skipped (no block found) or crashes used to vanish silently for the day. The student must see why. When the cause gets fixed the same day, the student still gets a test that day. When the cause looks like a bug, the student can report it to Helli in one click.

## Decisions (Helli)
- No command to type. The plugin itself notices that the cause is fixed and **Claude proposes** a time to the student.
- The proposed time is 30 min after the fix is noticed. The student may pick another one, up to 2 h after it, before midnight. Without an answer, the proposed time stands.
- The student's reply is free (outside the quota) **only if the prompt contains nothing but the answer to the proposal**. A prompt that also asks about the project is counted.
- Issue link for unexpected cases:
  - "no block written by you": first check the email of your commits, then report if it matches;
  - a crash while starting the test: report directly.
  - Expected cases (no git, no `user.email`, no file of the chosen technologies, every block already passed) get no link.
  - The repository is public.

## Approaches
1. The student types `/tutor:test HH:MM`. Rejected by Helli: one more command.
2. **Chosen**: the hook rechecks the cause on prompts, at most every 10 min. Once fixed, it records an offer and asks Claude, through `additionalContext`, to propose the time. Claude records the student's answer with `run.sh schedule HH:MM`, the same way it records `verdict`.
3. Plugin fixes the time with no dialogue. Rejected: the student must be able to choose.

## Design
- Day test states: `skipped` (with `reason` and `kind`: `fixable`, `no_block`, `passed`, `crash`), then `offered` (`at`, `latest`, `chosen`), then the normal `running`.
- `passed` is never rechecked.
- "Only the answer" (my call): the prompt is short (≤ 60 characters), has no `?`, and every word is a time, or an agreement word from a small list (ok, oui, yes, d'accord, ça me va, plutôt, vers, …). At most 2 free answers a day.
- The issue link is a prefilled `https://github.com/Hellisabd/tutor-ai/issues/new` URL. It holds the version, the OS, the Python version, the skip kind and the count of candidate files per extension. It never holds the code, file names or email.
- `/tutor:status` and the status line show the offered time.

## Left to the builder
Exact wording of the messages; agreement word list.
