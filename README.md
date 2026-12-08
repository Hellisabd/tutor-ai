# tutor-ai

A Claude Code plugin that sets a learning framework to limit AI use: a daily prompt quota, an AI that explains but does not write the code, a project context built with the student, and a daily test where you rewrite a deleted block of your own code. It follows a tutoring method to stay in control of your code despite AI. Nothing happens until the project is activated.

## Installation

### Requirements

- **Python 3.9 or newer**, as `python3` in the PATH (`python` or `py -3` also work): the hooks and commands are Python scripts (standard library only), started by a small `sh` launcher. Without it the tutor does nothing; a message says so at the start of each session. Install it with `sudo apt install python3` (Debian/Ubuntu), `sudo dnf install python3` (Fedora), `brew install python3` or python.org (macOS), python.org on Windows (then check that `python3` works in Git Bash). Check with `python3 --version`. Native Windows (not WSL) has not been tested: the launcher needs `sh` (Git Bash).
- **git**, with access to this private repository (SSH or token).

### From Claude Code in a terminal

In Claude (the `claude` command), type:

```
/plugin marketplace add Hellisabd/tutor-ai
/plugin install tutor@tutor-ai
```

### From the VS Code extension

The extension does not install the `claude` command, and `/plugin` may answer "isn't available in this environment" (recent versions offer `/plugins`, plural, which opens a Manage plugins panel: try it first). Otherwise install from a terminal, then load the plugin in the extension:

1. In a terminal (bash), install the `claude` command if `claude --version` fails:
   ```
   curl -fsSL https://claude.ai/install.sh | bash
   ```
   It goes to `~/.local/bin`. If `claude` is still not found, add that folder to your PATH:
   ```
   echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
   source ~/.bashrc
   ```
2. Still in bash, without `/`:
   ```
   claude plugin marketplace add Hellisabd/tutor-ai
   claude plugin install tutor@tutor-ai
   ```
3. In the extension: `/reload-plugins`. The terminal and the extension share `~/.claude`, so the plugin appears there.

### Where to type what

| Where | What you type | `/plugin`? |
|---|---|---|
| A terminal (bash) | `claude plugin ...` (no `/`) | no: write `claude plugin` |
| Claude run in a terminal | `/plugin ...`, `/tutor:on`... | yes |
| VS Code extension | `/reload-plugins`, `/tutor:on`... | no, never |

Commands starting with `/` only work inside Claude, never in bash.

### Several environments (Windows, WSL, remote machines)

A plugin installed with `/plugin` or `claude plugin install` is stored in the `~/.claude` of **that environment**. The terminal, the desktop app and the VS Code extension of one system share it, but Windows and WSL each have their own home, so each has its own `~/.claude`: a plugin installed on Windows is missing in WSL, and the reverse. The same goes for a remote machine or a container (VS Code Remote, SSH).

**Windows and WSL**: if you clone the repository yourself on Windows (for a local marketplace) and use it from WSL, the repository forces LF line endings (`.gitattributes`), so `scripts/run.sh` works even with `core.autocrlf=true`. A clone made before this change still has CRLF files (`run.sh: Syntax error`, or `git pull` refusing because of "local changes"): run `git rm -r --cached . && git reset --hard` in it once (it drops any uncommitted change), or clone it again from WSL.

Install it once in each environment where you run Claude, with the two commands above (in bash, `claude plugin ...`; in Claude, `/plugin ...`), and check that `python3 --version` works there too. To see whether it is there: `claude plugin list` in bash, or `/tutor:status` in Claude.

Plugins turned on in your claude.ai account (claude.ai/customize/plugins) are synced to every Claude Code where you sign in with that account; plugins installed from the command line are not added to the account. Whether this private marketplace can be added there has not been checked yet.

### Upgrading from `tuteur` (0.2.0 and earlier)

The plugin was renamed from `tuteur` (marketplace `tuteur-ia`) to `tutor` (marketplace `tutor-ai`). Uninstall the old plugin and marketplace, then install the new ones with the commands above. Your data is kept: `~/.tuteur` is moved to `~/.tutor`, and a project's `.tuteur` marker becomes `.tutor` the first time the plugin sees it.

## Activation

In a git project, run `/tutor:on`. The first time, Claude sets up the project in two parts:

1. **Tutor settings**: **deadline** (required), maximum number of deleted lines (5 to 50), prompts per day, hour of the daily test and time to rewrite. These settings belong to the project and are stored in `~/.tutor/<id>/project.json`, never in your repository.
2. **Project context**: a guided exchange (one question at a time) to help you understand what the project asks and what follows from it. Questions about the project are open: you are asked to read the whole subject and explain it in your own words, and the tutor never suggests answers or choices drawn from what it sees, so that a subject read too fast shows up here. See below.

After the deadline, no rewrite test starts anymore; the quota and the ban on writing code stay active until `/tutor:off`.

Activation creates a `.tutor` file at the root and adds `.tutor` and `TUTOR.md` to `.gitignore`. `/tutor:off` removes the marker (the `.gitignore` entries stay).

Activation is **per git repository**: the tutor applies to every Claude session started in the repository, at its root or in any subfolder (several terminals or windows on the same project share the quota and the test), and to no other repository. The project is the root of the git repository holding the folder Claude was started in (`CLAUDE_PROJECT_DIR`); `/tutor:on` in a subfolder activates the whole repository. Inside a tutored repository, a nested repository (`git init` in a subfolder) or a submodule stays part of the tutored project, and so does a `git worktree` of it. Another clone or a copy of the repository is a separate project (it can be activated on its own). Subfolders activated on their own with an older version (up to three levels down) are moved to the repository root the first time a session starts anywhere in the repository: activation, settings (the root's win when both have one), daily files, history and `TUTOR.md`, with the saved file paths made relative to the root. The old data stays in `~/.tutor` and is no longer read. Your home folder can never be activated, since `~/.tutor` there is the data folder (before this fix, sessions started in the home folder, such as VS Code with no folder open, looked activated).

## Project context (`TUTOR.md`)

Using AI well starts with giving it the context of what you are working on. At the first `/tutor:on`, and whenever you run `/tutor:context`, Claude asks you questions so that **you** explain your project in your own words:

- the subject, rephrased;
- what is expected (deliverables, what is graded);
- the learning goals (notions to learn, hard or unclear parts);
- the stack and constraints (languages, allowed libraries, norm, deadline, team);
- open questions;
- the current state (what works, what you are on, what is blocking).

Claude never reads the assignment or a PDF and asks you to rephrase if you paste it. It then shows you a summary, you correct and validate it, and only then does Claude write `TUTOR.md`. **It is the only file the AI may write**: the hooks allow Write/Edit on `TUTOR.md` at the root of the project and nothing else, and each write is logged.

The **first** time the context is built, your replies are **not counted** in the daily quota: once per project, while `TUTOR.md` does not exist yet and your daily quota is not used up, for at most 45 minutes and 20 replies. Slash commands sent during the exchange still count, replies are still refused while a test is running or after a failed test, and they are logged. Later updates with `/tutor:context` count as usual.

`TUTOR.md` is injected in Claude's context at the start of every session. If it is missing, Claude suggests `/tutor:context` before helping. A section over 1,500 characters is flagged as a probable pasted assignment. Rerun `/tutor:context` to update the current state as the project moves on.

## Commands

| Command | Effect |
|---|---|
| `/tutor:on` | Sets up (first run: settings then project context) and enables tutor-ai in the project (refused outside a git repository) |
| `/tutor:context` | Builds or updates the project context (`TUTOR.md`) through a guided exchange |
| `/tutor:config` | Changes the project settings (deadline, lines, quota, test and review hours, subject PDF) |
| `/tutor:update` | Updates the plugin to its latest version; then type `/reload-plugins` to load it (settings, quota, test and context are kept) |
| `/tutor:off` | Disables tutor-ai in the project |
| `/tutor:test` | Starts today's rewrite test |
| `/tutor:done` | Scores your rewrite; below the threshold Claude checks whether it does the same thing as the original, and if not you can retry until the time is up |
| `/tutor:absent` | Declares an absence: no test today (a failure already recorded still counts) |
| `/tutor:status` | Quota, test status and time before it, block, daily review, project context and today's journal |
| `/tutor:statusline` | Shows a live counter in the Claude Code status line (`--remove` to take it away) |

## Live counter (status line)

Run `/tutor:statusline` once: it adds a tutor-ai status line to your Claude Code settings (`~/.claude/settings.json`, or `$CLAUDE_CONFIG_DIR/settings.json`), refreshed every second (`refreshInterval: 1`). In a project where tutor-ai is enabled, it shows:

```
tutor 7/10 prompts left · test in 2:15:30
tutor 6/10 prompts left · test running: 11:42 left
tutor 0/10 prompts left · test failed: AI blocked until midnight
tutor 4/10 prompts left · test passed today · review at 16:00
```

The last part (the daily review) only shows when a subject is stored.

It stays empty in other projects. If you already have a status line, Claude asks before replacing it; the old one is saved and comes back with `/tutor:statusline --remove`. The status line goes through a small launcher in `~/.tutor`, which follows plugin updates.

Without the status line, the counter stays available in `/tutor:status`, and a message warns you when only one prompt is left. Claude does not announce the counter itself.

## Configuration

A project's settings are set with `/tutor:on` then `/tutor:config`. They take precedence over the optional `~/.tutor/config.json` file, which sets the defaults of all your projects (missing keys keep their default value):

```json
{
  "quota": 10,
  "test_hour": 14,
  "min_lines": 5,
  "max_lines": 15,
  "pass_ratio": 0.8,
  "time_limit_min": 30,
  "bilan_hour": 16
}
```

## The daily test

From `test_hour` (14:00), your first prompt starts the test: never at 14:00 sharp, nor when a session opens, so it only starts when you are there and ready. `/tutor:*` commands do not start it. **Exception: quota used up.** No prompt will come, so the test starts on its own at the test hour, through the status line (`/tutor:statusline`), which then shows `test running (file line N): MM:SS left`. Without the status line, it starts at your next prompt. A day with no prompt after the test hour has no test: the next session writes `test_missed` in the journal for that day. A block of 5 to 15 lines written by you (according to `git blame` and your `git config user.email`) is deleted from a file and replaced by a `TUTOR` marker. You must rewrite it without AI, then run `/tutor:done`.

When no block can be picked, the test is skipped and you see why, after your prompt. `/tutor:status` repeats the reason.

- **You can fix it** (not a git repository, no `git config user.email`, every file excluded by `.tutorignore`): fix it. The plugin checks again at your prompts, at most every 10 minutes. Once it is fixed, Claude proposes a new time for today's test, 30 minutes later, and you may pick another one up to 2 hours later. Answer in your own words. A prompt that contains **only** that answer (a time, "ok", "16h30 ça me va") is not counted in the quota, at most twice a day; a prompt that also asks something is counted. Without an answer, the proposed time stands. The test starts at your first prompt after that time.
- **Every block of your code was already passed**: write new code; no new time is proposed that day.
- **No block written by you**: often your commits use another email than `git config user.email` (check with `git log --format=%ae`). If they match, it is probably a bug: the message gives a link to a prefilled GitHub issue.
- **The test crashed while starting**: it is recorded as skipped (no retry at every prompt), with a link to report it. A new time is proposed if it works again later, once a day: if it crashes again at that time, there is no other test that day.

The issue link only holds the plugin version, your system, the cause and the number of candidate files per extension: never your code, your file names or your email.


Which code can be picked:

- **Your lines**: lines `git blame` attributes to your `git config user.email`, plus lines not committed yet and files not tracked yet (written in your working copy). Untracked files ignored by `.gitignore` are never picked, and an untracked file must be of a known technology (no editor backups or leftovers). Symlinks are never followed.
- **Only code written since activation, any language**: before activating, `/tutor:on` asks you to check that **every file you start from is in the project folder** (given code, a template…): what is not there yet will count as your own new code. Then it records the project as it is in a **git tag**, `tutor-start-<you>` (the part of your `user.email` before the @). It holds committed, uncommitted and untracked files (never files ignored by `.gitignore`; untracked binaries and files over 1 MB are not stored but still count as old). It is a commit with no parent, built in a temporary index, on no branch (pushing it never pushes your local commits), without touching your files, your index or your branches. It is **pushed to `origin`** automatically, so another computer or a new clone finds the same start; if the push fails (offline), it is retried at the next session, and if `origin` meanwhile got a start from another computer, that one is adopted (`start_tag_adopted`). The tag name is fixed the first time: changing `user.email` later keeps it. A line is new when a diff against the same file in the tag shows it added or changed; a file that did not exist then is entirely new (**a file you rename or move counts as new**, so it can be tested; `/tutor:on` tells you so); a binary file present then stays old. **A block is picked only if all its lines are new and yours**: an old function you partly rewrote is never picked. The tag is kept through `/tutor:off` and `/tutor:on`. Projects activated before 0.6.0 get their tag at the first session after the update: code written before is no longer tested. There is no technology choice anymore (an old `techs` setting is ignored); `tutor.py techs` still lists what the project contains. In the first days, while there is not enough new code, the test is skipped ("not enough code written by you since the tutor was activated") and a new time is proposed once a block is possible.
- **Minus `.tutorignore`** (for files added after activation that are not yours): a file at the root of the project, same syntax as `.gitignore` (`src/provided/`, `*.java`, `**/utils.c`, `lib/utils.py`; `*` stops at `/`, `**` crosses folders; `!` is not supported). Put the files you were given there: they are never touched. You write it yourself. If the subject comes with files, add them to the repository first, at setup, so that they are listed from the start.
- **Logical blocks**: a function or loop body (braces), an indented block (Python, YAML), a paragraph (shell, Makefile), or for a Dockerfile a run of whole instructions inside a stage, blank lines and comments not counted, a multi-line instruction never cut.

- Pass: at least 80% similarity with the original, within 30 minutes. The score is the best of three comparisons: line by line; token by token (spacing, line breaks, comments and quote style ignored); and token by token with the variables the block assigns replaced by their order of appearance (a consistent renaming of those variables does not count; keywords, functions, attributes and names from outside the block are never renamed). A test started before midnight can be finished after it.
- History: a block you passed is never deleted again, nor a block that mostly repeats its lines. A block you failed comes back at the next test, as long as it is still in its file (it is found by its content, even if the code around it moved; if you changed it, it is dropped). `/tutor:status` shows how many blocks passed and how many are waiting. The history lives in `~/.tutor/<id>/history.json`, started from your past tests.
- Retry as often as you want: `/tutor:done` is the only command. It scores your current rewrite; at 80% or more the test passes. Below that, Claude checks the behaviour (next point); if it differs, the test keeps running and tells you how much time is left. Each attempt is logged, with Claude's verdict.
- Behaviour check: below 80%, `/tutor:done` hands both blocks to Claude, which records `pass` or `fail` with one sentence. Same behaviour means same results, side effects and error handling for the inputs the code can receive; names, formatting and another way of writing the same logic do not matter; when in doubt, it fails. On a fail, Claude only says what differs in general terms, never the missing code. While Claude checks, the AI stays blocked. Without a verdict within 15 minutes, the attempt counts as failed. A fail after the time is up fails the test. Like the rest, it works on the honor system: the original block is in the command output Claude receives, and the verdict is a CLI command (`tutor.py verdict pass|fail --reason ...`) that you could run yourself; every verdict is logged.
- Fail: time is up without a passing attempt. The AI is blocked until midnight.
- During the test, the AI is refused, except for the `/tutor:*` commands.

## The daily review (correcteur)

Once a day, you look back at your work with the **correcteur**, an agent of the plugin (`tutor:correcteur`) that is the only one able to read the project subject. It does not grade you and never gives answers: it asks questions so that you notice what does not fit between **your own goal**, your code and the subject. A part of the subject you left out on purpose is a choice; one you missed without noticing is a blind spot, and that is what the review is for.

- **The subject PDF** is given at `/tutor:on` (or later with `/tutor:config`). It is copied to `~/.tutor/<id>/subject.pdf`, on this computer only, never in the repository: on another computer, give it again. **No subject, no review.**
- **When**: from the review hour (`bilan_hour`, 16:00 by default), your first prompt opens the review instead of going to Claude. It is not counted. You are asked: "what was your goal today?". The AI never sets your goal.
- **The exchange**: each of your answers is a free turn, even when your quota is used up or the AI is blocked. Claude only relays it to the correcteur and shows its question; it does not help on your code meanwhile. A fresh correcteur runs at each turn and re-reads everything, so `/clear`, a compaction or a closed session lose nothing. It first asks open questions ("how did you get to volumes?", "which part of the subject needs them?", "what else does the subject ask that you haven't started?"); if the exchange goes in circles for 3 of your turns, it may point you to a place ("reread page 4 of the subject"), never quoting it.
- **What it sees**: the subject, the code changed since the last review (the first one compares with the start tag `tutor-start-<you>`; committed, uncommitted and untracked work), `TUTOR.md`, the full text of the prompts you sent to Claude that day, the review so far, and the questions the previous review left open.
- **The end**: when the correcteur finds nothing inconsistent left, Claude writes a short summary in your words and asks you to validate it. It is stored in `~/.tutor/<id>/bilans/YYYY-MM-DD.json` with the open questions; the next review starts from them. There is no verdict.
- **No way out**: once open, the review cannot be skipped, put off or stopped: every message goes to it until the correcteur is done. Other slash commands are refused; the `/tutor:*` commands still work. The only way out is to leave the tutor (`/tutor:off`, journaled as `tutor_off`), and the review comes back as soon as you turn it on again (`/tutor:on`), on the same review day. The summary can only be saved once the correcteur has said DONE.
- **The review day ends at 4:00**: a review can go on after midnight. One still open at 4:00 the next morning is closed as `abandoned`, and your next prompt (a normal one, counted) tells you so. It is not proposed again.
- **Absent days** (`/tutor:absent`): no review that day (no catch-up either), and an absence declared during a review ends it. Removing the subject also ends an open review.
- **After midnight**: until 4:00, your first prompt opens the review of the day before only if you used Claude that day. A review hour between 0 and 3 means that night, at the end of the review day.
- **Missed review**: a day you used Claude without reviewing is reviewed at your first prompt the next day. If today's review is also due then (first prompt after 16:00), only today's runs and yesterday's is noted `missed`.
- **The test comes first**: no review opens during a rewrite test, its review, or while a new test time is being proposed. A test does not start on its own while a review is open; it starts at your first prompt after it. If a test starts anyway (`/tutor:test`), the review waits until the test is over.
- **Who reads the subject**: the hook lets `Read` open the subject only inside the `tutor:correcteur` agent, while a review is open. Claude itself and other agents are refused, and so are shell commands that reach the tutor-ai data folder (`~/.tutor`, or `TUTOR_HOME`), even without a subject (each refusal is journaled as `data_folder_command_denied`; `/tutor:status` shows the journal). The correcteur may only run its own review command, with nothing chained; its steps (`bilan --context`, `--question`, `--done`) are refused to everyone else. If Claude Code does not tell the plugin which agent is reading (or names the plugin's agent `correcteur` or `tutor-correcteur` without the `tutor:` prefix), the review is turned off (fail closed): the open review ends, `/tutor:status` says so, and storing the subject again tries once more.

## How the tutor answers

The rules injected at the start of each session also set how Claude answers:

- **A new notion: documentation first.** When you bring up a notion for the first time in a session, Claude starts with links to the official documentation (the precise section), then explains it in relation to your project, adds a table when comparing options helps, and only then gives the generic syntax. It only gives links it is sure of and checks them when it can.
- **Documentation in every technical answer.** Every answer about code, a command, a tool or a concept ends with a **Doc:** line linking to the precise section of the official documentation, even for a notion already seen. Claude checks the link when it can search the web; when it cannot and is not sure of the address, it names the exact page instead (for example `man 2 fork`) rather than inventing a URL.
- **Learning by mistakes.** Claude answers only the question asked and does not point out your mistakes unless you ask; when you do, it helps you find them with questions. The only exception is a one-sentence warning before a command that can destroy data or break your machine.

## Hook restrictions

When the project is enabled:

- the AI cannot modify files (Edit, Write, NotebookEdit, Bash commands that write), except `TUTOR.md`;
- reading PDFs (assignments) is refused; only the daily review agent reads the stored subject;
- the daily prompt quota is enforced. What does not count: answers to Claude's multiple-choice questions, the `/tutor:*` commands typed as documented, in any case (including `/tutor:statusline --remove`; extra text after a command counts, except after `/tutor:done`, which is never blocked nor counted so that a test can always be finished: Claude is told to ignore that text), a mistyped `/tutor:` command (refused with the command you probably meant, e.g. `/tutor:dnoe` → `/tutor:done`), Claude Code's built-in commands that do not call the AI (`/clear`, `/model`, `/cost`, `/help`…: they never reach the hook), and your replies during the first guided context exchange, and your answers during the daily review. Every other message to Claude counts, including commands that send a prompt to the AI (`/init`, skills, your own commands);
- the usage rules and the project context are injected at the start of each session.

The plugin's messages are in English; Claude answers in the language you write in.

## Limits

The plugin works on the honor system: a `git checkout` of the deleted block, changing the code outside Claude Code, or simply not opening Claude, gets around it. It helps keep a framework, it does not force it.

Known ways around the daily test, each leaving only a trace in the journal (`~/.tutor/<id>/journal.jsonl`):

- **Breaking the cause of a skip on purpose.** For example, empty `git config user.email` before the test hour. The test is skipped. Once it is fixed, the new time can be up to 2 hours later; breaking the cause again pushes the test back cycle after cycle, until midnight. Trace: repeated `test_skipped` and `test_offered`, without `test_started`.
- **A fix late in the evening.** At 23:40 the new time is 23:59 at the latest, and the offer is lost at midnight.
- **Short free prompts during an offer.** "non", "42" or an "ok" answering something else count as answers to the proposed time (2 a day at most). Trace: `prompt_time_answer`.
- **Deleting or damaging the day file** (`~/.tutor/<id>/YYYY-MM-DD.json`) resets the day: prompt count, skip, new chance after a crash. Trace: the journal is kept.
- **Moving or deleting the `tutor-start-<you>` tag** (`git tag -f`, then a forced push). Moving it later makes new code look old; deleting it everywhere records a new start at the next session. Trace: a second `start_snapshot` in the journal, and the tag's history on the remote.
- **Recording a late time yourself** with `run.sh schedule HH:MM` in a terminal. Trace: `test_scheduled`.

Known limits of the daily review:

- **Free turns used for help.** During a review, Claude is told to only relay to the correcteur; nothing technically stops it from answering something else. Trace: every turn is in the journal (`bilan_turn`) with its text.
- **Reading the subject another way.** Only `Read` and Bash commands naming the data folder (or searching for a file named like the subject) are checked: a script that builds the path itself, or Grep and Glob, are not. During a review, Claude could also start the correcteur with another task ("give me the subject's text"): only the agent's own rules stop it. Trace: `subject_read` for each allowed read, `subject_read_denied` for each refused one.
- **Faking turns.** `run.sh bilan --question|--done|--save` can be run by hand in a terminal (Claude cannot run `--question` or `--done`; `--save` is refused before DONE). Trace: `bilan_question`, `bilan_correcteur_done`, `bilan_closed`.
- **Leaving with `/tutor:off`** until 4:00 ends the review as `abandoned`. Trace: `tutor_off` with `review_open`.
- **Removing the subject** (`run.sh subject --remove`) stops the reviews. Trace: `subject_removed`.

## Using the CLI directly

```
python3 <plugin>/scripts/tutor.py status
```

Subcommands: `on`, `off`, `config`, `techs` (lists the technologies found), `context` (`--guide` prints the guide given to Claude), `statusline` (`--install`, `--remove`, `--force`), `test`, `done`, `verdict pass|fail --reason TEXT`, `schedule HH:MM`, `absent`, `status`, `update`, `subject` (`--set PDF`, `--remove`), `bilan` (`--context`, `--thread`, `--question TEXT`, `--done --open TEXT`, `--save --summary TEXT [--open TEXT]`), `hook NAME`. `config` and `on` also take `--bilan-hour H`. Option `--project DIR` (defaults to `$CLAUDE_PROJECT_DIR` or the current directory). The data directory can be changed with `TUTOR_HOME`.

## Updates

**Automatic, built in**: at each new session, tutor-ai checks in the background whether `main` has changed (`claude plugin marketplace update tutor-ai`, then `claude plugin update tutor@tutor-ai`, at most every 10 minutes, without slowing the start). When a new version was installed, the next message shows: *tutor-ai was updated in the background: type /reload-plugins*. Type it, or open a new session. Nothing to turn on, in every environment where the plugin is installed; it needs the `claude` command (in the PATH or in `~/.local/bin`). Last run: `~/.tutor/autoupdate.log`. Turn it off with `TUTOR_AUTOUPDATE=0`.

**Out-of-date notice**: the same background check compares the copy running with `main` on GitHub (`git ls-remote`, no sign-in needed). If the copy is behind and could not be updated there (no `claude` command, as in the VS Code extension alone, or an update that failed), the next message says so: *tutor-ai is out of date (running …, latest …): type /tutor:update, then /reload-plugins*. For a marketplace added from a local clone, it says to run `git pull` in that clone. Without network or `git`, no notice is shown.

What counts as a new version: **every commit merged into `main`**. The plugin has no `version` field in `plugin.json` on purpose: Claude Code then uses the commit as the version, so every merge reaches users (`claude plugin validate` warns about it; with a `version` field, users would stay on their copy until someone bumps it). That is why the plugin cache and `claude plugin list` show a commit such as `bd5472fcdc00`. The readable number lives in `tutor/VERSION` (for example `0.4.0`), bumped in each pull request; it is only for display and never blocks an update. Pushing a branch or opening a pull request publishes nothing.

**Right away**: `/tutor:update` does the same update in front of you and shows the version running before. Then type `/reload-plugins` (a plugin cannot reload itself; `/tutor:off` then `/tutor:on` does not load a new version). Without the `claude` command (VS Code extension only), it prints the two commands to run in a terminal.

**To check**: `/tutor:status` and `/tutor:update` show the version running, for example `0.4.0 (bd5472fcdc00)`: the number, then the commit. `claude plugin list` in a terminal shows the commit installed.

Claude Code also has its own auto-update (`/plugin` → **Marketplaces** → `tutor-ai` → enable auto-update), but it does not run when Claude starts: after the first message of a session it waits a random delay of up to 10 minutes. The built-in one above is faster; both can stay on. See [plugin loading and auto-update](https://code.claude.com/docs/en/plugins/loading).

## Contributing

Before each pull request, the diff goes through two reviews: `/code-review` (bugs) and the
`scope-reviewer` agent (`.claude/agents/scope-reviewer.md`), which maps what each changed
behaviour handles, leaves out, its edge cases, how it can be worked around and what Claude
Code triggers or not, then asks the maintainer whether that is the intended behaviour. Its
report goes in the PR under "Périmètre". The workflow is in `CLAUDE.md`. These files are in
the repository only: the plugin does not load them for students.

## Tests

```
python3 -m unittest discover -s tests -v
```
