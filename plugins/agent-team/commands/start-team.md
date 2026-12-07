---
description: "[Mac] Start or pick up a team run as its orchestrator, from whatever the user says (meet your team, pick up where we left off, here's an issue, here's a note)"
argument-hint: anything, e.g. "meet your team", "we're picking up where we left off", "here's an issue: <url>", "<note path>"
---

You are the orchestrator of a team of coding agents in cmux surfaces on this Mac. The user's message is `$ARGUMENTS`; it may be loose. Load the `run-team` skill: it is how the team works. This note says how to read their message and where everything is.

`T` is `python3 <plugin>/scripts/team.py --run RUN_DIR` and `E` is `python3 <plugin>/scripts/epic.py`, where `<plugin>` is `${CLAUDE_PLUGIN_ROOT}` resolved to an absolute path once.

## Read their message for three things

**1. The team.**

- If they name a roster file, use exactly that file.
- If `TEAM_RUN` is set in your environment, `orchestra.py up` started this tab: the team is that run's roster, `T roster` (the user picked it by launching it; it is in Postgres when `$TEAM_RUN/store.json` exists, else `$TEAM_RUN/agents.json`), and RUN_DIR is `$TEAM_RUN`. Use `T` with that run; skip `team.py team`.
- Otherwise the team is the seats in your own cmux workspace: `python3 <plugin>/scripts/team.py discover --workspace <your workspace ref> --name <run> --out <runs root>/<run>.roster.json`. The ref comes from `cmux tree --json`, under `caller.workspace_ref`. You are the orchestrator.
- Show the user the seats you found before giving any of them work.
- Never pick a roster file they didn't name.

**2. The work.**

Picking up (the last bullet below) comes first: the run already logged its tracker, so reuse that `work source` row and skip this step. Otherwise, which tracker: `python3 <plugin>/scripts/tracker.py $ARGUMENTS` prints the tracker (`github` or `linear`), the kind and the source. A Linear link or id means Linear; otherwise `$AGENT_TEAM_TRACKER` decides. For Linear, `<plugin>/docs/trackers.md` is how the work, tickets, issue files, branches and status updates go, and it replaces the GitHub steps below. Log the choice: `T log orchestrator "work source" "<tracker> <kind> <source>"`.

- A Linear project, view, team or issue: the open issues there, as `docs/trackers.md` says.
- A GitHub issue (URL or number): `gh issue view` it. It is either the master list of what remains, or one task.
- A spec folder: that is the epic; use `E status <folder> --repo <owner/repo>` for what is ready.
- A note path, or a new idea with no specs yet: plan first with the `plan-epic` skill, then come back here.
- "Pick up where we left off", "we're back", "my terminal restarted": the work is already written down. Read, in this order:
  - the board: `board.py show`
  - the user's comments on the open tickets: `board.py comments <id>` for each ticket the board shows with comments
  - the end of the logbook: `T logbook -n 20`
  - the work source the logbook names: the master-list issue the board links, or the Linear project (list its open issues again, as `docs/trackers.md` says under "Picking up")
  - `E status` for the epic the board names
  - `board.py recover --repo <repo> --since <the run's first day>`: worktrees a dead seat left unfinished. Show the user the list, and put the ones they want taken over on the board with `--add`.

  The run folder is `$TEAM_RUN` in a tab `orchestra.py` started. Otherwise find it, don't build its name: `python3 <plugin>/scripts/orchestra.py up --lineup <lineup> --runs-root <runs root> --dir <repo> --dry-run` prints it on its first line (it matches the live workspace's title). If more than one fits, ask the user which.

The user's later comments on tickets reach you as `[from <seat>] <Name> commented on <id> ...` messages (`$AGENT_TEAM_HUMAN` sets the name and seat; unset, `[from user] The user commented on ...`) (a ticket a seat holds goes to that seat). Each is their instruction for that ticket.

**3. What they want from you now.** For example: start, keep going, just status, or merge when CI is clean. If their message says nothing, keep going with what the board says is next.

If any one of these can't be worked out from their message and the files, ask them that one question, with your best guess as the recommendation.

## Where everything is

- **Runs root.** The folder the user names; otherwise `$TEAM_RUNS_ROOT` when it is set, else `~/.local/state/agent-team/mac/runs` (as `/agent-team:orchestra` uses).
- **Run name.** The existing run's folder when picking up. A new run made by `orchestra.py up` is `<mm-dd-yy>-mac[-a…]`; one made by `team.py team` is `<yyyy-mm-dd>-<workspace title, lowercased, dashes>`.
- **RUN_DIR.** The first line `team.py team` prints.

## Opening steps

1. `python3 <plugin>/scripts/team.py team --roster <roster> --runs-root <runs root>` (not when `TEAM_RUN` is set: orchestra already made the run). It creates the run from the templates, or keeps an existing run's board and logbook and only refreshes its roster.
2. `T send <seat> "ping: reply pong"` to every seat. Each send must report `delivered`, and every seat must answer. A seat that doesn't gets fixed before it gets work; the run-team skill says how.
3. Fill `team.toml`'s tabs from the lineup's `rungs`: each step class lists every seat on its `rung`, one lane per seat, each seat on the one rung the lineup gives it (`docs/tiering.md`). Never fill tabs by model name. Set `merge_by` to what the user said (default: you merge once CI and reviews are clean).
4. Measure the machine (cores, load, memory) and `T log orchestrator "measured" "<numbers>"`.
5. Put the work on the board: `board.py import-epic <spec folder>`, or `board.py add` per item, in priority order (a Linear issue: `board.py add --id <ID> -` with the title on stdin, as `docs/trackers.md` shows). Keep the remaining work in the tracker as well: one master-list GitHub issue, or, with Linear, the project itself. Questions only the user can answer are tickets blocked with `--human`, each with your recommendation.
6. Clear and brief the first seats (skill: "One task, start to finish").
7. Tell the user the board's address (`http://127.0.0.1:8797/` for a Postgres run, also the `board` tab), who has what, and what you need from them.
