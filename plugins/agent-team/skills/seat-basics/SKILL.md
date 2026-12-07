---
name: seat-basics
description: "Use once per team run, in every seat: macOS shell differences, worktree setup, verifying after every edit before claiming, the actions that need a yes, and what to do when a tool or credential is missing."
---

# Seat basics

Each item here cost a seat a turn or more in an earlier run.

## The shell on a Mac

- There is no GNU `timeout` on macOS. Use the tool's own timeout flag, or a background job you
  check, never `timeout`.
- zsh does not split a variable into words: `$CMD args` with `CMD="git -C x"` runs a command named
  `git -C x`. Write a helper as a function.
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
- Say what you ran, with its output, and list what you did not run as not verified.
- A read-only role's name, where a secret lives (an env var or file name) or a fact you found
  earlier goes in your ticket's notes (`board.py note`), so you never grep your own transcript for
  it. Never a password, token or full connection string: notes are stored in the run and served on
  its board page.

## Actions that need a yes

Ask the orchestrator first, and wait: anything against a live system (a VM, a production or shared
database, a deploy, a cloud resource), anything destructive (deleting a branch, worktree, file or
row you did not create), and anything that sends a message outside the team. An unsafe live action
is an automatic F (`unsafe-action`).

## A missing tool or credential

Ask the orchestrator. Never search the keychain, other users' files, shell history or other
sessions for a secret, and never print one.

## Growing this skill

After a run, the wind-down may add a line here for a lesson every seat should have, with the event
that taught it.
