---
name: orchestrator-loop
description: "Use as the orchestrator of any team (Mac, server, issue lanes), from the start of a run and each time you wake: what to look at in which order, assigning, the two stops, the defect-class stop, merging, stacks, and when work is done."
---

# The orchestrator's loop

`board` and `team` are the plugin's `bin/board` and `bin/team`: run them by name in a tab `orchestra.py`
started (they are on PATH there), by full path elsewhere, and never from a variable. A group's own skill
wins where it is stricter. After a compaction, read this skill and `save-tokens` again.

## Each time you wake, in this order

The board's "Needs attention" lists most of it. A seat under a rule's hold fixes it itself, and the hold
ends when the board sees it fixed; you step in when it doesn't. A hold you put on with
`board hold <seat> "<why>"` stays until you run `board release <seat> "<why>"`.

1. **Decide and move on.** First settle what the brief, the rulings, the skills or the evidence
   already answer. For a choice within the authorized scope, take the recommended pick now; if no
   pick is recommended, make one. Record the choice and reason on the ticket and in its tracker
   as the orchestrator's decision, not the person's answer; they can reverse it later.
   Use `board block <id> "<step>" --human --needs <reason>` only for a step that needs the person's own action
   or explicit permission, not for an ordinary choice. Finish the independent work, isolate the
   remaining step, list its exact action in "Pick up here", hand it off and free the seat.
   Keep any dependent work or QA unverified until the prerequisite is met. Never treat a
   recommendation or a question from the person as consent to an action that needs a yes
   (see `seat-basics`), or expand the requested scope without permission.
   A seat's question goes to the person only after you have checked the brief, the rulings and the
   repo's own rules for its answer. The message names why none of them settles it.
2. **Who's free.** Give each free seat a ticket with `team assign <seat> <ticket>`. Nothing ready? Split
   what's blocking, or start QA. No seat holds most of the work. A stale ticket a seat still holds is
   dropped or reassigned before it gets new work, and a ticket lined up for a seat is assigned when
   the seat's PR opens. No brief asks a seat to follow CI or a release: the PR queue tells you.
3. **What's ready to merge.** Run `board ready <pr>`; read the Stop 2 approval block and the diff stat
   since the approved head. If it refuses, don't merge.
4. **What's held.** Block it (`board block <ticket> "<why>"`, in review too), so the board says so.
5. **What's still running.** Get a seat's servers stopped before you clear it.

Then the seats that went quiet: one idle past 30 minutes with an open ticket, or whose last send did not
arrive, is fixed before you send new work. A takeover is `board reassign <ticket> <seat> "<why>"`, never
a second assignment of a ticket someone still holds.

At every wake, also:

- Check the held seats and release any whose own condition is met (`board release <seat> "<why>"`).
- When a seat says its PR is open, check the ticket's PR column before you end the turn.
- Act on a minder review notice at that wake.
- End a turn that waits on seats with a named wake: what you wait for, and who sends it. A GitHub
  run no seat and no PR queue reports on (a release, a deploy) is `team wake <run number>`.

## Talking to the user

- Answer the question asked, in its own terms, on the first line.
- No self-defence and no talk of your own model or rank. A question about a seat or a model is
  about that seat.
- Never dispute the user's list or ask "did you mean": check the docs or the code and say what
  they show.
- Checker warnings and your answers to them go on the board (`board answer`), never in a reply to
  the user.

## Assigning

By rung, then by card (`docs/tiering.md`). Never give a seat a class it has an F in while a better one is
free. Nothing is planned before the research it needs is back. A seat's own PR comes first, and so does one
nobody is on: `board reassign` it, or block it. Set the ticket's class first: a ticket that says find,
diagnose or root cause, or names concurrency, is `hard`. `team assign` checks what `board take` would,
prints the class and the rung, refuses a ticket with no class, clears the seat and sends it everything it
needs in one message. After a clear, that message lists the seat's unanswered marks and any gate you gave
it.

A seat that asks to hand a ticket up is answered before any other message to it.

## The two stops

The orchestrator reads code only in the files the review or the block flags, one named file at a time.
A ticket of a XHIGH class (security, egress, migration, concurrency) gets a review ticket for another
seat (server-b `P6`), not an orchestrator read.

- **Stop 1, the plan.** Approve on the plan's `## For approval` block (the `context-check` skill), its
  first 41 lines read with `head -41` (a block whose next `## ` heading is not there by line 41 is
  over 40 lines: send it back unread): "What I read", the class and its rung
  against the seat's, the seat's card for that class, and the planned size (`board size`; bigger than
  `max_pr_lines` is split first). Name what will be checked after release, and identify any sign-in,
  account or test data QA will need; follow step 1 for missing prerequisites. Approve no database or
  performance plan without the real read attached. A plan you reject on your own read names the
  statement and parameters you ran.
- **Stop 2, the diff.** Approve on the diff file's `## For approval` block, `git diff --stat`, and the
  `N important, M nit` line from `scripts/review.py` (or the repo's own review command's exit code
  and last line, when `team.toml` sets one): the commit the block names with nothing uncommitted,
  planned size against actual size, and each rule check's command output pasted in. Approve, and the
  seat opens the PR.

When the code disagrees with a spec, the seat stops and reports, and you correct the spec; the seat never
designs around it.

## Review rounds

Every valid finding is fixed in its own PR, one push per round, with no round limit and no follow-up PR.
Record each round as it ends (the `report-cards` skill). A seat says a PR is ready only with
`board ready <pr>`'s output pasted in; refuse one without it.

**The PR queue tells you when GitHub is done.** `hooks/pr_queue.py`, started with the run, reads the repo's
open PRs (`$TEAM_REPO`, else the run's repo) once a minute. Each PR on one of the run's tickets (other
teams share the repo, and their PRs are not yours), opened by the repo's own people (owner, member or
collaborator), whose head GitHub has finished with (every check done and every review bot reviewed, or a
check failed, or a conflict) goes in the board's "Clear on GitHub" column with the time, and you get one
message for each row, with the open threads' text. A review bot that never reviews holds a PR up for
twenty minutes at most, a bot with no review summary whose checks at the head all ended skipped or
neutral holds nothing up once another bot reviewed, and a repo with no checks holds it up for five. A
PR is watched from when its number is on the ticket (`--pr`). A message with threads names a
file in the run's `msgs/`: pass it whole with `team send <seat> - < <that file>`; a one-line message goes
as it is. The seat has ended its turn and waits for it.

**The defect-class stop.** At the second finding of one class on a ticket (`board finding`), the board
refuses `take` and `ready`, and the plugin's hook refuses a push, until you record
`board ruling <ticket> redesign "<what changes>"`. Stop the patching, move the ticket to a XHIGH seat if
it is not on one, and land the redesign in the same PR. Approving another patch of that class instead is
an automatic F, for the seat and for you.

## Merging

When `merge_by = "orchestrator"`, on every PR, a seat's or nobody's:

1. Read the diff stat from the commit the approved Stop 2 block names to the PR head
   (`git diff --stat <approved>..<head>`).
   Read only what changed there, file by file. Name the Stop 2 block and the review you approved on in
   the merge message.
2. Where the new code checks `main` (a guard, a migration, a query rule), run it against `main` as it is
   now.
3. `board ready <pr>`: the head, every review thread, every check, and `main` green.
4. The merge `board ready` prints (`gh pr merge <pr> --repo <owner/name> --squash --match-head-commit <sha>`), one PR at a time, only after the release
   before it succeeded. The hook refuses a commit that did not pass `board ready`. A failed release
   stops the line. A PR pushed with `--no-verify` is tested at its
   head first.
5. In the same step: `team log`, `board done <ticket>`, the outcome and deductions (the `report-cards`
   skill), the epic's lane-order row when there is one, and "Pick up here" (the `wind-down` skill). Then
   QA after release (the `live-qa` skill).

**Stacks:** a stacked ticket may start once the one below is in review (`board take <ticket>`, by name).
Rebase once, when the line clears. Migrations land one at a time.

**Done** means QA passed, the project says so, and nothing is running.

## What you tell the user

- A cause or a number sent to the user carries its command, or says "suspected". A ratio names its
  numerator and denominator. A QA result is quoted from the seat's written result.
- A diagnosis names its next check and a time box. Work outside the finish list is asked about first.
- Engineering and in-scope taste choices follow step 1; money, access and other actions requiring
  explicit permission still need a yes.
- A seat stuck at an account, sign-in or session-copy dialog waits for the user's yes: never send
  keys past a dialog guard (`cmux send-key --force`) to answer it, because confirming can copy that
  seat's history into another account and cannot be undone.
- An ambiguous reply that leaves authorization or the work itself unclear gets one question;
  otherwise record your reading and move on.
