# Scope reviewer — short design (approved by Helli, 2026-12-03)

**Intent.** Helli wants to know, before each merge, the exact scope and limits of what was
just written. Past examples: the prompt counter counted `/tutor:*` commands; the rewrite
test could delete the same block several times. Neither was a bug of the code against
itself: nobody had spelled out what the code covers and what it does not.

**Goals.** One agent whose `.md` Helli controls, versioned in the repo, that produces a
factual map of each changed behaviour: handled, not handled, edge cases, ways around it,
and what Claude Code triggers or not (backed by the official docs), then 3 to 5
"is this what you want?" questions.

**Non-goals.** It does not judge whether the method makes sense (Helli has no fixed guide
line when adding a feature), and it does not hunt for bugs: the classic `/code-review`
keeps doing that.

**Approaches considered.** (1) each of two reviewers writes its part and Claude merges;
(2) a third agent dedicated to the recap; (3) reviewers only find bugs and Claude writes
the recap with no `.md`. Helli picked: classic `/code-review` + **one** custom agent
(`scope-reviewer`) covering plugin and code together.

**How it is used.** Before every PR and after each new set of changes: run `/code-review`
and `scope-reviewer` on `origin/main...HEAD`; fix the bugs; paste the scope table in the PR
under "Périmètre"; send the questions to Helli in the thread before the merge. Written in
`CLAUDE.md` and the README.

**Left to the builder.** Wording of the agent, tools (read-only + WebFetch for the docs).
