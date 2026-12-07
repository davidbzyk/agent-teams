# Report cards, run {{run}}

One section per round, one card per agent, written after `team.py tally --round N`.
Grades are measured, never typed: copy each card's grade and its reasons from `board.py cards`. Replacements are proposals to the user, never done by the orchestrator.

## Round N, <date>

### <tab>, <model>

- Grade: <A-F, with each graded item's reason, from `board.py cards`>
- Numbers: assignments <n>, first-try passes <x/y>, PRs merged <m>, mean review rounds <r>, follow-ups <f>, regressions <g>, median minutes <t>
- Step classes this round: <classes, and which was new to them>
- Did well: <one or two plain lines>
- Got past them: <defects, with the task and the step that found each>
- Next: keep | try on something else: <class> | propose replacing: <why>
