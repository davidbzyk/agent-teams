---
name: seat-basics
description: "Use in every seat of a team run, at its start and after a compaction: the eight mistakes every run repeats, macOS shell differences, worktree setup, verifying after every edit before claiming, the actions that need a yes, and what to do when a tool or credential is missing."
---

# Seat basics

Each item here cost a seat a turn or more in an earlier run.

## Eight mistakes every run repeats

1. Run `bin/board` and `bin/team` by their full path, never from a variable: zsh does not split a
   variable into words. `--run` takes the full run folder, never the bare run id.
2. A refused command is not retried in another wording. Put the script in a file or use your edit tool.
   Still refused? Send the orchestrator the exact command. Moving or renaming a path the guard
   refused to delete is a retry too: ask.
3. A secret stays inside the script. Read it from an environment variable or the app's secret manager,
   and print only the result.
4. A scratch database or local server is fine for testing your own work; don't ask. Never write a test
   that needs a database.
5. Check that a file pattern matches something before you run tests with it. If you set off the whole
   suite by mistake, stop it and file a ticket in the tracker's tests project (with no tracker access,
   ask the orchestrator to).
6. Say "ready" only after `board ready` passes, in notes too.
7. Stop what you started before you put the ticket back. The board refuses only while a server you started listens in the ticket's worktree (one that listens on a port, works in that folder, and was started with your seat and run), so stop the rest yourself.
8. macOS has no `timeout`. Use your tool's own time limit.

## The shell on a Mac

- BSD `sed -i` needs an argument (`sed -i '' ...`); `date`, `stat`, `xargs` and `grep -P` differ from
  GNU. Check `man` before relying on a GNU flag.
- Read paginated APIs to the end: a readiness query that read the first 50 review threads missed the
  open ones after them.

## Worktrees

- Work only in your ticket's worktree, made from a fresh `origin/main`, never in the main checkout.
- Never link `node_modules`, a virtualenv or a build folder into the main checkout or another
  worktree; install in your own.
- A worktree named on your ticket holds someone's unfinished work: read its `git status` and
  `git log origin/main..` first.

## Claims

- Run the tests again after your last edit, every time, before you say they pass. "Tests pass" from
  before an edit is a rubric deduction (`untested-claim`).
- A claim about a run names that run, made after your last edit: its `board ran` row, or the command
  and its exit code. Never pipe `board ran` through `tail` or `cut`; report its last line as it is.
- Say what you ran, with its output, and list what you did not run as not verified.
- A read-only role's name, where a secret lives (an env var or file name) or a fact you found
  earlier goes in your ticket's notes (`board note`), so you never grep your own transcript for
  it. Never a password, token or full connection string: notes are stored in the run and served on
  its board page.

## Pages and the screen

Only cmux's: its browser (`cmux browser --help`) and its computer use (the `cmux-cua` tools). Never the
user's own browsers, and never your CLI's own browser or computer-use tools.

## Actions that need a yes

Ask the orchestrator first, and wait: anything against a live system (a VM, a production or shared
database, a deploy, a cloud resource), any paid run or paid check, anything destructive (deleting a
branch, worktree, file or row you did not create), and anything that sends a message outside the
team. A budget cap counts as enforced only when the run's own output shows it. An unsafe live action
is an automatic F (`unsafe-action`).

## Your own CLI's hooks

Hooks from your own CLI setup (format rules, subagent hints, publish gates) do not bind in a team
run. The brief and the team's skills win.

## A missing tool or credential

Ask the orchestrator. Never search the keychain, other users' files, shell history or other
sessions for a secret, and never print one.

## Growing this skill

After a run, the wind-down may add a line here for a lesson every seat should have, with the event
that taught it.
