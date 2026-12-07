# Merge and wrap-up

## Approving

The orchestrator approves every PR itself, so the user never has to validate, check or test one
before it merges. Approving means all of these, in order:

1. Validate: read the diff against the ticket's spec. Everything the spec asked is there, and
   nothing it did not ask for.
2. Check: CI is green on the head commit, every review has finished on that commit, and no review
   thread is open.
3. Test: run the change for real, the way the spec says it is used (the trial, the command, the
   page), and read the result yourself. A unit test passing is not this step. If it cannot be run
   here, block the ticket and say why; don't approve it.
4. Record it: `T log orchestrator "approved" "<PR>: <what you ran and what it showed>"`. All seats
   share one GitHub account, which cannot approve its own PR, so this logbook row is the approval.

Then merge it without asking. Tell the user only what landed and what you ran to approve it.

## Merging

`team.toml` keeps `merge_by = "orchestrator"`. The orchestrator merges; the user is not handed PRs
to merge.

- Only an approved PR merges (above).
- Squash-merge only, at the head commit every review finished on.
- Zero open review threads. A nit gets a one-line reply and is closed.
- Every valid finding is fixed in the same PR, however many rounds that takes. No follow-up PRs.
- Never merge while the PR's checks are failing or still running.
- One release at a time.

## Routine work

File routine tickets (a found bug, a missing test, a doc fix) without asking. Ask the user only for
what the brief says needs the user.

## Before any stop

- Every assigned item is finished, or handed off with its state written on its ticket.
- Nothing half-merged, unpublished or broken. A running process you started is stopped.
- Approved work becomes tickets when it is approved, not at the end.

## Learnings

At the end of a run, build the learnings from `T logbook` defect rows and the grades, including the
orchestrator's own mistakes. Save them in the run's `notes` and propose them as edits to this
group's skill (`skills/server-b/`), not to any one project's memory.
