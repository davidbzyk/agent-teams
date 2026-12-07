# Tiering: which seat gets which work

Every team reads this file: each lineup's `rungs` names the seats, and this file says what each rung
does.

## The ladder

Rungs are by what the work is, not by who is free. Each seat sits on exactly one rung, so the lanes a
team starts are fixed before the first ticket.

| Rung | Work | Seats (reasoning as the roster runs them) |
| --- | --- | --- |
| MAX | judgment, design, security, architecture, database, second looks | Opus (xhigh), Neon |
| HIGH | build to a settled spec, fix findings | Sol (high) |
| MEDIUM | smaller settled specs and fixes | Sonnet (xhigh), Terra (xhigh), DeepSeek (max), Grok 4.7, Hydrogen |
| LOW | near-mechanical: research, data work, PR watching, clerk, publish loops, renames | Haiku (xhigh), Luna (xhigh) |

The seat named `grok` runs Grok 4.7 through `cursor-agent`; Cursor and Grok Build are one CLI now.
The intended reasoning is xhigh for Neon and for Grok; the roster runs both at high today. Reasoning
levels are set in each roster and are not changed from here.

## Step classes to rungs

| Step class (`team.toml`) | Rung |
| --- | --- |
| research | LOW |
| mechanical | LOW |
| build | MEDIUM for a small settled spec, HIGH for a larger one |
| hard | MAX |
| database | MAX: SQL, migrations, triggers, locking, index and query-plan work |
| review | MAX, or HIGH from another model family than the builder |
| ruling | the orchestrator |

A ticket goes to a seat on its class's rung. When every seat on that rung is busy, a seat on a higher
rung may take it; a seat on a lower rung never does. `board.py take` refuses a class whose rung is
above the seat's.

The orchestrator is never the runner. Trials, prunes, watches, CPU pinning and publish loops go to a
LOW seat, even when the orchestrator could do them faster.

Lessons that set this table: security reviews and security-critical builds on LOW seats were missed
or wrong; a MAX builder spent a day on bulk metadata rewrites; a HIGH seat spent a day on a
mechanical publish loop; an orchestrator running trials itself competed with its own seats; database
guards, migrations and query-plan work on MEDIUM and LOW seats grew into five-PR chains.

## Where a seat's rung lives

In each lineup (`lineups/*.json`, and issue-lanes' `lineups/lanes.json`), under `rungs`: each rung
lists `model_window` names from the lineup's roster, every seat once.

## Trying and moving a seat

`explore_per_round` tries a seat on a step class it has no grade on, at or below its own rung, never
above it.

A seat changes rung only between runs, and only on grades (`grading.md`):

- Up one rung: after 3 graded tickets in one step class, a seat averaging B or better is proposed one
  rung up.
- Down one rung: two D or F grades in a row in one class.

A move is a proposal to the user, with the cards that support it. The user edits the lineup's
`rungs`; the orchestrator never does.
