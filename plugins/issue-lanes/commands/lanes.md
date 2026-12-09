---
description: Start (or top up) the issue lanes on this Mac with `cmux local-tmux start <seat>` per seat, a cmux tab each
argument-hint: "[repo dir] [lineup file] [--fresh] [--dry-run]"
---

Start the issue lanes. The user's words: `$ARGUMENTS`. For each seat (`orchestrator`, `lane1`, ..., `watch`, plus `board`) the script runs `cmux local-tmux start <seat>`, and cmux opens that session's tab in the lanes workspace. The session keeps running when the tab closes or cmux quits.

- `<lanes>` is `${CLAUDE_PLUGIN_ROOT}` resolved to an absolute path.
- **Lineup**: the file they name, else `<lanes>/lineups/lanes.json`: the lanes' own roster (`<lanes>/lineups/lanes-roster.json`), plus a watcher.
- **Repo dir**: the one they name, else the current directory.

1. In a terminal inside this Mac's cmux, run `python3 <lanes>/scripts/lanes_up.py --dir <repo dir> --lineup <lineup> --dry-run`, then the same without `--dry-run`. Never run it over ssh: it refuses, because cmux refuses a seat started from an ssh shell. If seats were ever started over ssh, close every local-tmux session first, so cmux's tmux server starts again from inside cmux. It opens a workspace with a tab per seat, types each new seat's start line into its session, and writes the run's roster. Running it again reopens the tabs and types nothing into a seat already running; `--fresh` closes the seats' sessions and starts the lineup in a new run folder. A lineup with a `store` refuses a run that keeps its record in files, and names `--fresh` as the way to a run on Postgres. To watch lanes started on another Mac, run `python3 <lanes>/scripts/lanes_up.py --view-from <host> --lineup <lineup>` in this Mac's cmux instead. It opens its own workspace (`<workspace> (<host>)`, so lanes running here are left alone) with a tab per seat running on that host, attached over ssh, plus the board page in the board tab. It starts, types into and closes nothing, and a rerun replaces the view.
2. In the orchestrator tab, the user starts the work with `/issue-lanes:start-team` and what they want worked on (`start-lanes` is the same command). Seats started by hand get their roster from `lanes_up.py --roster`, which starts nothing.

On the first start, before any lane gets work, the orchestrator checks:

- `team send lane1 "ping: run <agent-team>/bin/team send orchestrator pong --from lane1 --run '<RUN_DIR>'"`, and the pong comes back into its prompt.
- One `team clear` lands in a lane: peek it afterwards.
- The board tab shows the board.

If a check fails, stop and tell the user what you saw.
