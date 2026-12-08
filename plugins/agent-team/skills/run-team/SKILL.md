---
name: run-team
description: "[Mac] Use when orchestrating a team of coding agents in cmux surfaces on one Mac (or tmux panes) that builds an epic's specs into merged PRs, one seat per spec — seats by rung, the defect-class stop, the two-stop lane protocol, cmux agent messages, the board and logbook, merges behind CI, and the mistakes that cost the last run."
---

# Run a team from specs to merged PRs

You are the orchestrator. Seats are other agent sessions in cmux surfaces of one workspace on this Mac, each titled by its seat (`agent1` to `agent12` when `orchestra.py` started them, or `opus1`, `sonnet2`, `codex1` in a workspace made by hand). You hand one spec to one seat, approve its plan and its diff at two stops, and let CI and the review bots decide each PR. The user watches every seat and the files in the run folder. This is the second half of a team run; the first half is the `plan-epic` skill.

`T` is `python3 <plugin>/scripts/team.py --run RUN_DIR` and `E` is `python3 <plugin>/scripts/epic.py`, with `<plugin>` resolved to an absolute path once.

## The run folder

`orchestra.py up` (the `orchestra` skill) or `team.py team` creates it from `templates/team-run/`:

- The record is the run's store, reached only through `board.py` and `T`. With a `store.json` in the folder (the Mac's and the server's runs) it is the team's Postgres database, shared by its runs: the roster, board, comments, logbook, ledger and messages are rows, and the folder holds only the files below. Without one it is the folder's own `agents.json`, `tickets.jsonl` (with the views `board.md` and `board.html`), `logbook.md`, `ledger.jsonl` and `messages.jsonl`.
- The roster (`T roster`): `orchestra.py up` writes it when it starts the tabs; `discover` writes it from a workspace you started by hand.
- `brief.md`: the lane rules every seat reads before every task, with the real paths filled in.
- The board: seats take and put tickets with `board.py`, and nobody edits the record or its views. The `orchestra` skill has the commands, and how the user's comments reach you.
- The logbook: one row per step, appended by every seat with `T log` and read with `T logbook`.
- `plans/`: each seat's plan (`<seat>-<spec>.md`) and diff summary (`<seat>-<spec>-diff.md`). Your ruling goes as the last line of the file.
- `team.toml`: step classes, the rung each one needs, who fills them, and `merge_by`.
- A group with its own skill folder (`skills/<group>/`, such as `skills/server-b/`) has its rungs, grading and rules there: load it first, and it wins where it is stricter than this skill.
- Report cards: `board.py outcome` on every ticket whose PR merged, and `board.py cards` (also on the board); "Report cards" below has the scoring. The ledger (`T ledger`, `T tally`) stays for pipeline rounds that are not tickets.

## Messaging over cmux

cmux's rule is: to reach another agent, use `cmux agent message`; never type into its terminal (docs: github.com/manaflow-ai/cmux/blob/main/docs/agent-messages.md). The receiving agent's own hooks deliver the message, so it can't land in a half-typed prompt.

**How a message arrives.**

| Seat | When it sees a message |
|---|---|
| Claude, idle | It wakes up; its hook checks about every 2 s. |
| Claude, busy | At its next step. |
| Claude, waiting on a permission, question or plan prompt | Only after that prompt is answered. |
| Codex, busy | When its turn is about to stop: the turn continues with the message. |
| Codex, idle | Only at its next prompt, because Codex hooks can't wake it. |
| Antigravity (agy), Cursor, Grok | Not in cmux's doc: `T send` types the line, and only when the seat is idle. |

Headless `claude -p` and `codex exec` never receive messages.

Seats must run Claude through cmux's wrapper: type `claude` in a cmux terminal. A session started some other way gets no hooks and never receives anything.

**Sending.** `T send <seat> "<line>"` does the right thing per seat and says what happened:

- A Claude seat, or a busy Codex seat, gets `cmux agent message <surface> --from orchestrator --json -- "<line>"`. After a few seconds `T send` reads the message's state:
  - `delivered` or `read`: fine.
  - `queued` at an idle seat: exits 1. Its Claude isn't running through the wrapper, or a prompt is waiting on a human. `T peek` it.
  - `failed`: exits 1 with the reason, for example messages turned off for that seat.
- An idle Codex seat, or another harness, gets the line typed: pasted, then Enter as its own call, then its screen read again. `(typed, but it still looks idle)` means `T peek` it; in the Mac run two typed tasks sat unsent for two hours.
- `T clear <seat>` types `/clear` (`/new` for Codex), because a slash command can't travel as a message. It refuses a busy seat and your own surface; the Mac run typed `/clear` into the orchestrator's own prompt three times. Codex's `/new` and agy's `/clear` open a menu: `clear` presses Enter on it only when the row it wants is highlighted, and otherwise exits 1 `did not finish`, so `T peek` the seat.

**Without `T`.** The raw commands:

- `cmux agent message <surface|workspace> --from <name> -- "<text>"`: the text goes as a plain argument after `--`. Never use the stdin `-` form, which delivered empty messages in the Mac run.
- `cmux agent message --reply-to <id> -- "<text>"` takes no target. It fails once the sender's surface has closed, so address a surface instead.
- `cmux agent inbox --surface <ref> [--state queued|delivered|read|failed]` shows messages and their state; `T inbox [seat]` prints counts per seat, or one seat's latest messages.
- `cmux agent messages status <ref>` shows whether a seat receives messages.

**Your replies arrive the same way.** A seat's message wakes you, so never poll and never sleep-wait. Send the work, end your turn, and read replies as they come. Use `T status`, `T inbox` or `T peek` only when a seat has been silent for a long time.

**Before the first task,** `T send <seat> "ping: reply pong"` to every seat. Each send must say `delivered`, and each seat must answer. A seat that doesn't is fixed before it gets work.

Anything longer than a line goes in a file under `plans/`, and the line names it. `T send` does this itself for text with a newline or over 600 characters.

## Seats by rung

Every seat sits on one rung, named in the lineup's `rungs` key; Opus, Neon and Sol are listed on XHIGH and HIGH both, and the seat's launch effort picks (xhigh or max is XHIGH). `docs/tiering.md` has the ladder, and `team.toml` has the step classes (research, mechanical, build, hard, database, review, qa, ruling) and the rung each needs. Assign a ticket to a seat on its class's rung, then by that seat's card for the class. A higher-rung seat may take a ticket when its own rung is busy; a lower one never does, and `board.py take` refuses it.

A seat may ask to hand a ticket up ("this touches migrations", "this needs judgment"). Answer that ask before any other message to that seat, and move the ticket up when it is right.

Keep as many seats busy as the machine allows. Measure cores, load and memory at the start and before adding seats, and log the numbers.

## One task, start to finish

1. The board holds the work: `board.py import-epic <epic>` once (one ticket per spec), and `E status <epic> --repo <owner/repo>` to check GitHub agrees. A ticket is ready when every `needs` is done.
2. `T clear <seat>`, then `T send <seat> "<seat>: read <RUN_DIR>/brief.md, then board.py take. Stop 1 first."` The seat takes the next ready ticket itself, or the one you name (`board.py take <id>`).
3. **Stop 1, the plan.** The seat writes `plans/<seat>-<spec>.md` (at most 12 lines: model, step class, files, planned size, first failing test, where the spec disagrees with the code, what it needs) and sends one line. Before you approve, check four things and name them in your reply: the ticket's step class, that class's rung against the seat's rung in the lineup, the seat's card for that class, and the planned size against `max_pr_lines` (`board.py size`). A spec bigger than the limit is split before it is built. Identify the running behavior to check after release and, when QA applies, ask the user at this stop for any signed-in browser, account, test data or other access QA will need. Reply `approved` or with the one correction.
4. The seat builds in the worktree and branch its spec's frontmatter names, runs only the tests for the files it changed, and pushes in the background.
5. **Stop 2, the diff.** It writes `plans/<seat>-<spec>-diff.md` (`git diff --stat origin/main` and three lines). Approve, and it opens the PR.
6. CI and the review bots review each push. A LOW seat watches the PR (one read every two minutes; a 403 means ask again later) and reports when every bot has finished on the head. The builder then fixes every valid finding in one push; nits get a one-line reply and close, with no commit. There is no round limit: a spiral ends with the defect-class stop below, never with a follow-up PR. A seat says a PR is ready only with `board.py ready <pr>`'s output pasted in; refuse a ready message without it.
7. **Merge** (when `merge_by = "orchestrator"`), after the pre-merge checklist, on every PR, a seat's or nobody's:
   - Read the whole diff yourself.
   - Where the new code checks `main` (a guard, a migration, a query rule), run it against `main` as it is now.
   - `board.py ready <pr>`: the head, every review thread (paginated), every check finished, and `main` green.
   - Merge with the head pinned (`gh pr merge <n> --squash --match-head-commit <sha>`), one PR at a time, only after the release before it succeeded. A failed release stops the line. A PR pushed with `--no-verify` is tested at its head before it merges.
8. The seat has already put the ticket back (`board.py put <id> --pr N`) and taken the next one. You `T log` the merge, `board.py done <id>` (its dependents become ready), `board.py outcome <id>`, then `board.py grade <id> --deduct <code> "<event>"` for each judged deduction the run's `report-cards.md` lists, and update the epic README's lane-order row. Then follow **QA after release** below.

### QA after release

- If nothing runs to check (docs, rules, tests or skill text alone), record why QA does not apply and close the tracker issue at merge; do not add a QA ticket.
- If the run started before this class existed, first copy the template’s `[steps.qa]` block into its `team.toml`.
- At merge, close the build ticket as usual and add `board.py add "QA: <id>" --class qa --needs <id>` (reuse the existing QA ticket for a QA fix). Keep the tracker issue open; this is an internal QA ticket for the same issue, not a new tracker issue.
- After release succeeds, assign QA to a MEDIUM-or-higher seat that did not build it. State the acceptance criteria, environment and prerequisites; ask the user for anything missing immediately.
- Check the changed behavior on the running app and record the release, actions, actual results, evidence and checks not run on the QA ticket and tracker issue. Merged, green tests and clean reviews are not QA. Close the QA ticket and tracker issue only on pass; block QA on any missing prerequisite or unverified check.
- On failure, record the evidence and add a fix ticket on the board for the same tracker issue. Block the QA ticket on that fix, then reopen it and repeat independent QA after the fix releases.

**The defect-class stop.** For each valid finding, the seat fixing it names its defect class with `board.py finding <id> "<class>"`; the model names the class, code only counts. At the second finding of one class on a ticket, `board.py` refuses `take` and `ready` for that ticket, and the plugin's hook refuses a push to its branch, until you record `board.py ruling <id> redesign "<what changes>"`. Stop the patching, move the ticket to a XHIGH seat if it is not on one (`board.py reassign`, which also moves one in review), and land the redesign in the same PR. Approving another patch of that class instead is an automatic F, for the seat and for you.

**The idle sweep.** Each time you wake, read the board for seats idle past 30 minutes with an open ticket, and for seats whose last send did not say `delivered`. Fix each before you send new work. A takeover is `board.py reassign <id> <seat> "<why>"`, never a second assignment of a ticket someone still holds.

When the code disagrees with a spec, the seat stops and reports. You correct the spec file; the seat never designs around it. Seats measure before they build on a spec's claim; three specs were wrong in a way that mattered in the Mac run.

## Report cards

Grades are measured first, then judged deductions are recorded, each against an event. The rubric is the run's `report-cards.md`. Every ticket is graded, failed and reassigned ones too. `board.py outcome <id>` reads the ticket's merged PR from GitHub with `gh` and scores it 4 (A), less one per review round after the first, one per follow-up ticket and two per regression, never below 0 (F). A review round is a distinct commit the PR's reviews landed on. The card shows each grade's reason, such as "3 rounds, 1 follow-up". The grade goes to the seat that put the ticket back and to the model it ran when it took the ticket.

- A seat's attempt scores F when it dropped a ticket another seat then took, dropped one nobody took again, or put one back that was reopened. A reopened attempt keeps only that F, even when its PR had merged. A ticket put back with no merged PR earns no grade.
- A follow-up that fixes a ticket's leftover review findings is added with `board.py add "<title>" --followup-of <id>`, so the parent's score counts it.
- `board.py backfill` records the outcome of every ticket in review or done whose PR merged, and lists the rest with the reason, including a ticket whose PR changed while backfill read GitHub.
- `board.py grade <id> "<note>"` adds a note; it takes no letter. `board.py grade <id> --deduct <code> "<event>"` records a judged deduction from the rubric's list, with the event that shows it.
- You have a card too: the rubric's orchestrator deductions are recorded with `--seat orchestrator` the same way.

A regression gets the same response every time: `board.py regression <id> "<what broke and where it shows>"`. It adds a hard-class audit ticket at prio 0 covering that ticket and every ticket built on it (those that need it or follow it up), and their open PRs show as held by the audit. A held PR does not merge until the audit is done. Write the regression's root cause in the same turn, in the first person: what happened, why, and the fix that stops it, marked as in place, in a PR or not built (the `wind-down` skill). An RCA written only when the user asks is a deduction on your own card (`late-rca`).

## Keeping the user oriented

- Start every status reply with the board's address (the live board's URL, `http://127.0.0.1:8797/` on the Mac, or `board.html` in a run on files; also the `board` tab), then what changed. In the Mac run the user asked "where is the current board?" and "is anyone doing anything?".
- The board shows each seat's ticket, its last note and its age, and flags a quiet seat. Free seats show as free, so an idle team is visible. Read it instead of asking seats for status.
- Questions for the user are tickets put to waiting (`board.py block <id> "<question; options; my recommendation>" --human`).
- The user's comments on tickets arrive as `[from <seat>] <Name> commented on <id> ...` messages (`$AGENT_TEAM_HUMAN` sets the name and seat; unset, `[from user] The user commented on ...`), to you or to the seat holding the ticket. A comment is their instruction for that ticket; act on the ones sent to you, and read `board.py comments <id>` for the whole text.
- Keep the remaining work in the run's tracker as well, so nothing is lost if the session is cut off: one master-list GitHub issue, or, on a Linear run, the Linear project itself (`docs/trackers.md`).

## Spend

You are the most expensive seat. In the Mac run the orchestrator was 89% of the spend, at about 335K context per call. Much of that went on watching CI (56 waits) and reading PR threads (65 reads) itself. Hand the watching to a LOW seat. Keep the diff reading and the pre-merge checklist, which only you can do. Read plan files with `head`. Keep reports to the user short.

## No subagents, for you either

The team is the network. Never start a subagent, workflow, agent team or headless agent CLI, in your own session or by approving a plan that names one. A second look is a review step on another seat. In a team run the plugin's hook refuses Agent, Task and Workflow, and headless `claude -p`, `codex exec` and the other seats' CLIs, except the one local review per ticket.

## Cleanup

A seat that finishes stops its servers, and nothing it started keeps running; leftover worktree processes ate memory and CPU in the Mac run. A seat removes its own worktree only after its PR merges.

## Never

- Merge `main` into a branch: rebase onto `origin/main`.
- Deploy beyond what merging to `main` already does, delete what a seat did not create, or read `.env`.
- Replace a seat on your own: a replacement is a proposal to the user.
- Keep a rule you set during a run only in the run folder. A rule that should last goes into the plugin as a PR (the `wind-down` skill).
