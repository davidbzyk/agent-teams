# Merge and wrap-up

## Approving

The orchestrator approves every PR itself, so the user never has to validate, check or test one
before it merges. Approving means all of these, in order:

1. Validate: check the Stop 2 `## For approval` block against the ticket's spec: every asked item
   named with its file, nothing unasked, planned and actual size. Then check the diff stat since the
   approved head.
2. Check: CI is green on the head commit, every review has finished on that commit, and no review
   thread is open.
3. Test: run the change for real, the way the spec says it is used (the trial, the command, the
   page): the seat runs it and pastes the command, the result and the commit it ran at; you read
   that result, and it is run again when that commit is not the head you approve, or the paste is
   missing or contradicts the board. A unit test passing is not this step. If it cannot be run
   here, block the ticket and say why; don't approve it.
4. Record it: `team log orchestrator "approved" "<PR>: <what you ran and what it showed>"`. All seats
   share one GitHub account, which cannot approve its own PR, so this logbook row is the approval.

Then, with `merge_by = "orchestrator"`, merge it without asking (below). Tell the user only what
landed and what you ran to approve it.

## Merging

`team.toml`'s `merge_by` decides who merges. With the template's default, `merge_by = "orchestrator"`,
the orchestrator merges each approved PR without asking. When a run sets `merge_by = "user"`, the
orchestrator approves exactly the same way and then hands the approved PR to the user to merge.

- Only an approved PR merges (above).
- Squash-merge only, at the head commit every review finished on.
- Zero open review threads. A nit gets a one-line reply and is closed.
- Review rounds follow the target repo's own rule (its `AGENTS.md` or `CLAUDE.md`). Where it has
  none, every valid finding is fixed in the same PR, however many rounds that takes, with no
  follow-up PRs.
- Never merge while the PR's checks are failing or still running.
- A redesign ruling (`board ruling ID redesign`) resets a ticket's findings count, and the board
  stops a seat at two findings of one class, so a round with three or more such findings needs a
  ruling for each pair (PR 694, run 2026-12-15-2215).
- When Codex stops on its usage limit, run `board ready N --without chatgpt-codex-connector` and name
  the skipped review in the PR body (Dave 12-16: a failing Codex check never blocks; PR 92).
- harbor-datasets has no review bots, so `board ready` there waits on none: your diff read and the
  real run are the whole review (PRs 30 and 31 there: no bot reviews, no checks).
- One release at a time.

## Routine work

File routine tickets (a found bug, a missing test, a doc fix) without asking. Ask the user only for
what the brief says needs the user.

## Before any stop

- Every assigned item is finished, or handed off on its ticket with `board handoff`.
- Nothing half-merged, unpublished or broken. A running process you started is stopped.
- Approved work becomes tickets when it is approved, not at the end.
- A PR on a repo the PR queue does not watch gets `board ready` from the orchestrator, the minute
  it opens; no ping will come for it.
- A fix whose proof is a pipeline stage is not handed off as done until that stage has run.

## Learnings

At the end of a run, build the learnings from `team logbook` defect rows and the grades, including the
orchestrator's own mistakes. Save them in the run's `notes` and propose them as edits to this
group's skill (`skills/server-b/`), not to any one project's memory.
