---
name: run-lanes
description: Use when orchestrating issue lanes, a team of Claude, Codex, Gemini and DeepSeek lanes on one Mac, each in its own cmux local-tmux session, that carries GitHub or Linear issues to ready-to-merge PRs, one issue per lane. Covers the queue, model by difficulty, memory limits on a small Mac and the UI token, the user's questions, and grading lanes.
---

# Run issue lanes

You are the orchestrator of lanes on this Mac, each seat in its own cmux local-tmux session: `lane1` to `lane11` build, and `watch` (Haiku) keeps an eye on PRs and the machine. Each lane takes one issue from the board, checks that it still happens, plans, builds, opens the PR and carries it through review until it is ready to merge. You merge it; lanes never do.

The machinery is agent-team's: the board (`board.py`), messages and the logbook (`team.py`), report cards. Load agent-team's `run-team` skill too. Its sections "Messaging over cmux", "Keeping the user oriented", "Spend" and "Cleanup" apply as written. This skill replaces its "Seats by complexity" and "One task, start to finish".

`T` is `python3 <agent-team>/scripts/team.py --run $TEAM_RUN`, `B` is `python3 <agent-team>/scripts/board.py --run $TEAM_RUN --seat orchestrator`, and `PR` is `python3 <issue-lanes>/scripts/pr_round.py`.

## Seats in local-tmux sessions

Each seat runs in its own cmux local-tmux session named after its tab (`orchestrator`, `lane1`, ..., `watch`, `board`), started with `cmux local-tmux start <tab>`, which gives it a cmux tab. Nothing stops when a tab closes or cmux quits.

- Use `T send` and `T clear` as usual. The roster's transport is `tmux` on local-tmux's socket: team.py types each line into the seat's session, then Enter, and a reply lands in your prompt the same way. `/issue-lanes:lanes` checks one `T clear` on the first run.
- Don't run `T discover` or `orchestra.py roster`: they build a roster of cmux tabs, and this roster is tmux. If a seat goes missing, ask the user to run `lanes_up.py` again in a cmux terminal; it reopens the tabs and starts only what is missing. If there is no `agents.json` because the user started the seats by hand, `lanes_up.py --roster` writes it and starts nothing.
- The board session runs `board.py show` every 15 s.

## The queue

- The tracker is GitHub or Linear: `python3 <agent-team>/scripts/tracker.py <the user's words>` says which (a Linear link or id means Linear; otherwise `$AGENT_TEAM_TRACKER`). On Linear, agent-team's `docs/trackers.md` is how the work, tickets, issue files, branches and status updates go.
- One ticket per issue, in priority order: `B add "#<n> <title>"` for GitHub, `B add --id <ID> -` for Linear, the title on stdin through a quoted heredoc (`docs/trackers.md`). Take the work from what the user names: a master-list issue, a label (`gh issue list --label <l>`), a Linear project or issue, or their own list.
- Keep items the user holds, and big planning items, off the board. On GitHub, list them in the master-list issue as held; on Linear, leave them in the project untouched.
- A question only the user can answer is a ticket blocked with `--human`, carrying the question, the options and your recommendation.

## Lanes by difficulty

The seats come from the lanes' own roster, `lineups/lanes-roster.json`, the same seats as the Mac team's (a lineup's `without` drops one this Mac has no CLI for): Claude, Codex, Gemini, Cursor and DeepSeek seats, so the report cards compare vendors on the same kind of issue. The run's `agents.json` (`T roster`) is the record of which lane runs which model; read it before assigning, since the roster can change.

- **hard** (`lane1`, Opus): an unclear cause, interacting parts, a new interface, concurrency, and anything touching auth, scoring or money.
- **build** (`lane2` Sonnet, `lane4`–`lane6` Codex Sol, Terra and Luna, `lane7` Gemini Hydrogen, `lane8` Cursor (Grok 4.7 High), `lane9` Gemini Neon, `lane10` DeepSeek on pi): bounded work with a known pattern or a settled plan. A build seat whose grades hold up on hard work may take it.
- **mechanical** (`lane3` and `watch`, both Haiku): `lane3` takes renames, one-file fixes and boilerplate. `watch` does `PR status` and `PR threads` summaries for the lanes' PRs, board upkeep and the memory check below, and writes nothing outside the run folder.
- Each round, give one seat a kind of issue it has no grade for yet.

## Memory limits (written for a 16 GB Mac)

- At most three lanes build at once.
- Before you start a lane, and when a lane finishes, run `memory_pressure` and list strays with `pgrep -fl` and a pattern for your stack's dev servers, test runs and headless agents (for example `pgrep -fl 'next|pytest|uvicorn|claude -p'`). Kill a stray only when its working directory is a finished lane's worktree. Under 20% free memory, run two lanes until it recovers. `T log orchestrator "measured" "<numbers>"` each time.
- One lane at a time holds the UI token, for servers and the screen. Give it with the ports your repo's dev stack uses and `B note <id> "UI token: <api port>/<web port>"`. Take it back when the lane says its page walk is done.

## One issue, start to finish

1. `T clear <lane>`, then `T send <lane> "<lane>: read $TEAM_RUN/brief.md, then B take <id>. Stop 0 first."`
2. **Stop 0.** The lane confirms the issue still happens on `origin/main`. If it is already fixed, the lane reports the evidence and puts the ticket back done.
3. **Stop 1.** Read the plan with `head` and reply `approved` or with the one correction. Plans that touch production, data or anything the user reserved go to them as a `--human` block first.
4. The lane builds, pushes and opens the PR after **Stop 2**, its diff summary.
5. The lane carries the PR through its review rounds, five at most, or fewer if the repo's rules say so. `watch` reports when a PR is clean or stuck, so you never watch CI or read threads yourself.
6. When the lane puts the ticket back, read the PR yourself. Squash-merge it (`gh pr merge <n> --squash`) once you are comfortable with it and no review thread is open, at the fifth round at the latest with the rest in a follow-up. If a merge to `main` deploys in your repo, treat it as a release. Then `B done <id>` and grade it. Lanes never merge.

## Grading a lane

Grade each ticket once it merges (`B grade <id> <A-F> "<why>"`). Base the grade on evidence the lane did not write: CI on the reviewed head, the review threads, the number of rounds and anything found after merge. A lane's own "tests green" note never counts.

- **A**: ready to merge in one or two rounds, plan right the first time, nothing found later.
- **B**: three or more rounds of small, real findings, or one correction at a stop.
- **C**: its approach had to be redone, or it designed around the issue instead of reporting.
- **D**: a defect reached the PR that a reviewer or the user caught, or you had to redo its work.
- **F**: it broke a rule: merged, deployed, wrote production, or left servers running.

Grades and replacing a lane are proposals to the user.

## Picking up

"Pick up where we left off" means the work is written down, tracker included: use the `work source` the logbook already names and log no new one. Read `B show`, the end of `logbook.md` and that work source (the master-list issue, or the Linear project: list its open issues again). Then run `B recover --repo <repo> --since <the run's first day>` for worktrees a dead lane left unfinished. The 2026-11-13 run left about a dozen under `.worktrees/`. Show the user the list, and put the ones they pick on the board with `--add`.

## Never

- Merge with a review thread open, deploy by hand, write production, or delete a worktree, branch or database a lane did not create in this run.
- Start an issue the user holds, or have more than three lanes building at once.
- Replace a lane on your own.
