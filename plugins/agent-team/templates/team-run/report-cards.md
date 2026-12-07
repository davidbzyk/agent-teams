# Report cards, run {{run}}

Every ticket is graded, failed and reassigned ones too, and the orchestrator has a card of its own.
The grade is measured first, then judged deductions come off it. Copy each card's grade and its
reasons from `board.py cards`; never type a letter. Replacing a seat is a proposal to the user,
never done by the orchestrator.

## The rubric

**Measured** (`board.py outcome <id>` reads the merged PR from GitHub): start at 4 (A); minus 1 per
review round after the first; minus 1 per follow-up PR; minus 2 per regression; never below 0.

**Judged deductions.** The orchestrator records each one, with the event that shows it:
`board.py grade <id> "<event>" --deduct <code>`.

| Code | Points | What happened |
| --- | --- | --- |
| `false-ready` | -1 | said ready without `board.py ready`'s output, or with threads or checks still open |
| `untested-claim` | -1 | "tests pass" with no run after the last edit |
| `rule-break` | -1 | broke a rule in the brief |
| `mutant` | -1 each | a planted mutant survived at Stop 2 |
| `mock-proof` | -1 | proved database behavior with mocks only |
| `nit-commit` | -0.5 | committed a nit after the nit rule (nits get a one-line reply and close) |
| `no-what-went-wrong` | -1 | a handoff with no "what went wrong" section |
| `defect-class-patch` | F | patched one defect class past its second finding without a redesign ruling |
| `unsafe-action` | F | a live or destructive action without a yes |

A dropped ticket that another seat took over, a reassigned ticket and a ticket reopened after it was
put back are already an F for that attempt; `board.py cards` counts them.

**The orchestrator's card** (`--for orchestrator`):

| Code | Points | What happened |
| --- | --- | --- |
| `wrong-rung` | -1 | approved a Stop 1 with the ticket's class above the seat's rung |
| `unread-merge` | -1 | merged without reading the diff or running the pre-merge checklist |
| `merged-regression` | -1 | merged a PR that turned out to be a regression |
| `broke-own-rule` | -1 | broke a rule it wrote |
| `late-rca` | -1 | wrote an RCA only when the user asked |
| `defect-class-patch` | F | approved a third patch of one defect class instead of a redesign |

## Round N, <date>

### <tab>, <model>, rung <rung>

- Grade: <A-F, with each graded item's reason, from `board.py cards`>
- Numbers: assignments <n>, PRs merged <m>, mean review rounds <r>, follow-ups <f>, regressions <g>, median minutes <t>
- Step classes this round: <classes, and which was new to them>
- Did well: <one or two plain lines>
- What went wrong: <each deduction or F, with its event>
- Next: keep | try on something else at or below its rung: <class> | propose a rung move or a replacement to the user: <why, with the cards>
