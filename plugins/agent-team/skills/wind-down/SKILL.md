---
name: wind-down
description: "Use at the end of a team run, by the orchestrator and every seat: handoffs with a what-went-wrong section, the RCA in the same turn a regression or failure shows, and every change the team agreed on turned into a plugin PR before the run ends."
---

# Winding down a run

In the run this skill came from, the wind-down asked each seat only for state and next steps, so
no handoff named a mistake. The run's list of eleven mistakes and the user's rules about them lived
only in a tracker comment, and the agreed next steps were left as a parked ticket and a branch with
no PR.

## Each seat's handoff

The run folder's `handoffs/<seat>.md`, or the group's handoff place:

- **State:** each ticket you held, its branch, PR and what is left.
- **What went wrong:** each mistake, yours or one you saw, with its owner and the event or PR that
  shows it. "Nothing" is a claim: check your board history and review threads first. A handoff
  without this section is a deduction (`no-what-went-wrong`).
- **Next step:** one line per open ticket.

## The orchestrator

1. **RCA in the same turn.** When a regression or a failed ticket shows, write its root cause then,
   in the first person: what happened, why, and the fix that stops it happening again, marked as in
   place, in a PR, or not built. An RCA written only when the user asks is a deduction on your own
   card (`late-rca`).
2. **Grade everything** by the run's `report-cards.md`, failed and reassigned tickets too, with an
   event for each deduction.
3. **Agreed changes become plugin PRs.** A rule the team agreed on during the run goes into the
   plugin (its skills, brief, board or hook), as a PR opened before the run ends. A rule that lives
   only in the run folder or a tracker comment is lost.
4. **Grow the toolkit.** A lesson a seat should have had goes into the matching toolkit skill
   (`database-work`, `review-findings`, `seat-basics`, `research-brief`) as a line or a reference,
   with the event that taught it.
5. **QA before completion.** Do not call a run or project done until every released change has a
   passed independent QA result or a recorded reason that nothing runs to check. Failed and
   unverified QA keep the QA ticket and tracker issue open, even after the build ticket closes.
6. Tell the user what was merged, what QA passed or remains open and who holds it, and what went wrong.
