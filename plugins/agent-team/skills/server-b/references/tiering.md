# Tiering: which seat gets which work

## The ladder

Rungs are by what the work is, not by who is free.

| Rung | Work | Seats (reasoning as the roster runs them) |
| --- | --- | --- |
| MAX | judgment, design, security, architecture, second looks | Opus (xhigh), Neon |
| HIGH | build to a settled spec, fix findings | Opus, Neon, Sol (high) |
| MEDIUM | smaller settled specs and fixes | Sonnet (xhigh), Terra (xhigh), DeepSeek (max), Grok 4.7 |
| LOW | near-mechanical: clerk, watch, publish loops, renames | Haiku (xhigh), Luna (xhigh) |

The intended reasoning is xhigh for Neon on MAX and for Grok; the roster runs both at high today.
Reasoning levels are set in `lineups/server-roster.json` and are not changed from here.

Gemini Hydrogen is in the roster but not on the ladder yet. Until it is placed, give it nothing
above LOW and only as an `explore_per_round` trial.

## Step classes to rungs

| Step class (`team.toml`) | Rung |
| --- | --- |
| mechanical | LOW |
| build | MEDIUM for a small settled spec, HIGH for a larger one |
| hard | MAX |
| review | MAX, or HIGH from another model family than the builder |
| ruling | the orchestrator |

The orchestrator is never the runner. Trials, prunes, watches, CPU pinning and publish loops go to a
LOW seat, even when the orchestrator could do them faster.

Lessons that set this table: security reviews and security-critical builds on LOW seats were missed
or wrong; a MAX builder spent a day on bulk metadata rewrites; a HIGH seat spent a day on a
mechanical publish loop; an orchestrator running trials itself competed with its own seats.

## Where a seat's rung lives

In the group's lineup, `lineups/server-b.json`, under `rungs`: each rung lists `model_window` names
from the roster. A seat may sit on two rungs (Opus and Neon are on MAX and HIGH); the step class
decides which one a ticket uses.

## Moving a seat

Seats move only inside their own group's lineup, and only on grades (`grading.md`):

- Up one rung: after 3 graded tickets in one step class, a seat averaging B or better is proposed one
  rung up and tried there through `explore_per_round`.
- Down one rung: two D or F grades in a row in one class.

A move is a proposal to the user, with the cards that support it. The user edits `rungs`; the
orchestrator never does.
