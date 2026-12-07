# Changelog

All notable changes to the plugins in this repository. Versions are per plugin.

## agent-team 0.9.0 and issue-lanes 0.4.0

- One rung per seat in every lineup. Each lineup's `rungs` names each seat once (MAX Opus and Neon, HIGH Sol, MEDIUM Sonnet, Terra, DeepSeek, Grok and Hydrogen, LOW Haiku and Luna), and `team.toml`'s step classes (research, mechanical, build, hard, database, review, ruling) each need a rung. The ladder moved to `docs/tiering.md`, shared by every team. `board.py take` refuses a class above the seat's rung and the first-ready pick skips one; a higher rung may take a lower class. Seats are tried only at or below their rung, and move rungs only between runs, by the user. `add`, `note` and `import-epic` record a ticket's `--class`; specs carry `class` and an estimated `size`, and `import-epic` warns on a spec over `max_pr_lines` (1,500 in the template).
- The seat that runs Grok 4.7 through `cursor-agent` is named `grok` in every lineup and roster (was `cursor`).
- The defect-class stop. `board.py finding <id> "<class>"` records a valid review finding's defect class, named by the model; at the second finding of one class the ticket is stopped, and `take`, `finding`, `ready` and a push to its branch are refused until `board.py ruling <id> redesign "<what changes>"`. No round limit and no follow-up PR for leftover findings (AGENTS.md rule 5 too).
- `board.py ready <pr>` reads the PR's head, every page of its review threads, its checks and the default branch's checks, and says what is not ready. `board.py size <id>` counts changed lines outside tests and lockfiles against `max_pr_lines`. `board.py reassign <id> <seat> "<why>"` moves a ticket; the seat that held it scores an F for the attempt.
- Grades are measured, then judged: `report-cards.md` is a strict rubric with deduction codes, `board.py grade <id> "<event>" --deduct <code>` takes points off a ticket's grade (an automatic-F code makes it 0), and the orchestrator has its own card (`--for orchestrator`).
- A PreToolUse hook (`hooks/hooks.json`) acts only in a team run (`TEAM_RUN` set): it refuses the Agent, Task and Workflow tools, Bash commands that start a headless agent CLI, and a push from a stopped ticket's branch. `scripts/review.py <id>` is the one local Sonnet review per ticket, before the first push. Every roster starts Claude seats with `--disallowedTools Agent,Workflow` and Codex seats with `-c agents.enabled=false`.
- A toolkit of skills seats read by path, whatever their CLI: `database-work` (migrations, triggers, quoting, testing without a database, and digests on indexing and query plans), `review-findings` (with code-quality notes), `seat-basics`, `research-brief` (with David Ondrej's MIT-licensed research-prompt, licence included) and `wind-down` (handoffs with a what-went-wrong section, the RCA in the same turn, agreed rules as plugin PRs). The brief has a toolkit table, rung and CLI notes, team-mode overrides of general skills, and send fallbacks.
- `run-team` and `run-lanes` say the same: seats by rung, the hand-up rule, the pre-merge checklist (`board.py ready`, `--match-head-commit`), the idle sweep, every ticket graded, and no subagents for the orchestrator either.

- CI no longer runs the test suite (the `tests` workflow is gone), to save Actions minutes. Run it locally before opening or updating a PR; CONTRIBUTING.md has the command.

- Groups get their own skill: `skills/server-b/` is the server-b team's operating manual (rungs, grading, no subagents, check before relay, rulings, liveness, wrap-up), with its references beside it, and `/agent-team:start-backlog` loads a group's skill first when one exists; a group without one (`server`) starts as before. Grading adds a judged conduct score (context, care, follow-through, communication, each 0 to 2 with evidence) beside the counted outcome, and the orchestrator assigns by the combined grade, worked out by hand from `B cards` and the conduct notes until the board computes it. `lineups/server-b.json` lists its seats by rung under `rungs`; `team.toml` step classes name a rung instead of a model. The server roster starts seats without an agent-starting tool: Claude seats with `--disallowedTools Agent,Workflow` instead of `--teammate-mode in-process`, Codex seats with `-c agents.enabled=false`. The lane brief bans subagents with no exceptions, keeps heavy jobs within the CPU share the orchestrator gives, a build hold sent as an orchestrator message, and a "This run's rulings" section, and asks for tokens and spend on every put-back.

- Grades are measured instead of typed. `board.py outcome <id>` reads the ticket's merged PR from GitHub with `gh` and scores it 4 (A), less one per review round after the first, one per follow-up ticket (`add --followup-of <id>`) and two per regression, never below 0 (F); the board shows each grade's reason. A seat's attempt scores F when it was dropped and taken over, dropped and never taken again, or reopened after it was put back, and a reopened attempt keeps only that F even when its PR had merged. `board.py regression <id> "<evidence>"` adds a hard-class audit ticket for the ticket and everything built on it, and their open PRs show as held until the audit is done. `board.py backfill` records every merged PR not yet scored, and skips a ticket whose PR changed while it read GitHub. `grade` now takes only a note, and the report cards gain Merged, Rounds, Follow-ups and Regressions columns.

- The root README's "Start a team" lists every team (Mac, MacB, issue lanes, alert triage, both server teams) with its lineup, workspace, board and launch command. `lineups/mac-b.json` is a second Mac team beside `mac.json`, started with `AGENT_TEAM_MAC_LINEUP`. Alert triage names its lineup in `/issue-lanes:start-team`.
- A team's first Postgres run no longer imports the Mac's newest file run (`importrun.py` is gone): it starts empty. Lineups without a `store` still run on files.
- `AGENTS.md` holds the rules for coding agents working in this repository; `CLAUDE.md` imports it.

- `lanes_up.py` (and `launch/lanes`) starts again after a Mac restart: it prunes the seats' dead local-tmux registry rows (`cmux local-tmux cleanup --prune`, which touches no live session) before starting, instead of failing with "session identity changed".

- `lanes_up.py --view-from HOST` (also `launch/lanes --view-from HOST`) is back: it opens its own workspace on this Mac (`Issue Lanes (HOST)`, so lanes running here are never replaced) with a tab per lane running on another Mac, each attached over ssh, plus that Mac's board page. It starts, types into and closes no seat, and it attaches a prefixed lineup's sessions (`triage-lane1`) under their plain tab names.
- Every shipped roster's orchestrator runs `claude-opus-5-5` at high effort (was Fable).
- The Mac and issue-lanes rosters drop the Gemini Carbon and Argon seats; Gemini runs on Hydrogen and Neon, both at high. The Mac team is now `agent1`–`agent10`.
- One lineup everywhere: the Mac, server, issue-lanes and alert-triage rosters have the same seats (lanes `lane1`–`lane10`).
- Cursor's agent CLI replaces the Grok Build seat: `cursor-agent --yolo` on `grok-4.7-high` (no fast variant). `T` knows its busy line, its `/clear`, and that it keeps the last prompt in its input, so it sends Ctrl-U before typing to it. Grok stays a supported CLI for rosters that name it.
- Review follow-ups for Linear and two teams: `B add -` reads the title from stdin, so a Linear title in a quoted heredoc never reaches the shell; GitHub links with `?query` or `#fragment` are recognized; picking up reuses the run's logged tracker; on Linear runs the orchestrator creates the issue for discovered work before the ticket; run ids are unique across every team sharing a database; a server seat is live by its own (prefixed) tmux session; and the Mac viewer takes the team and workspace from the server's lineup.

- Two teams on one Linux server. A server lineup's `sessions` prefix names its tmux sessions (`b-orchestrator`, ..., `b-board`), and its `lineup` name keeps its registry (`~/.local/state/agent-team/<lineup>/agents.json`), lock and cmux workspace (`workspace`) apart. `lineups/server-b.json` is a second team beside `server.json`. Without a prefix nothing changes, except that the agent-registry lock file is now named per lineup.

- Linear as a work source beside GitHub issues. `scripts/tracker.py` picks the tracker from the start command's words (a Linear link or id means Linear) or `AGENT_TEAM_TRACKER` (`github` by default). On Linear the orchestrator reads and updates the project through the Linear MCP server, tickets take the Linear id, each seat reads its issue from `plans/issues/<ID>.md`, and PRs say `Fixes <ID>`. The project replaces the master-list GitHub issue. See `plugins/agent-team/docs/trackers.md`.

- Python 3.14 is the floor, on the Mac and on the Linux server.
- The quick starts run as written from the root of a fresh clone.
- `.env.example` lists every setting with its default, for copying into `~/.zshenv`.
- `launch/server-from-mac`: when ssh cannot reach the server, the error names the ssh host, the lineup it came from, and the two ways to fix it.

## agent-team 0.8.0 and issue-lanes 0.3.0 (first public release)

- First release from this repository, moved out of a private plugin collection.
- The person running the team is a setting: `AGENT_TEAM_HUMAN` names them on the board and in questions, and their seat is the name in lowercase (default `user`). `board.py block --human` marks a question for them. Board events from earlier versions are still read.
- The Linux server setup is generic: `server/`, `launch/server`, `launch/server-from-mac` and `lineups/server.json`, with `ssh_host`, `host_repo` and `host_lineup` in the lineup and `AGENT_TEAM_SERVER_LINEUP` to point at your own.
- `launch/mac` takes `AGENT_TEAM_MAC_LINEUP`, and runs go under `~/.local/state/agent-team/mac/runs` on a Mac and `~/.local/state/agent-team/lanes/runs` for issue lanes and alert triage, unless `TEAM_RUNS_ROOT` says otherwise (the server: `AGENT_TEAM_STATE`).
- `launch/lanes` and issue-lanes' `lanes_up.py` find each other both in a git checkout and in a Claude Code plugin install. `AGENT_TEAM_DIR` and `ISSUE_LANES_DIR` override the lookup.
- `cmux-orchestra-mac-layout` requires its ssh destination as an argument.
- `launch/server-from-mac --check` only reads the server's lineup and board address. It used to run the server's starter, which started any missing seats.
- The board takes comments from tailnet devices: it called `tailscale whois <ip> --json`, which the CLI rejects, so every tailnet post was refused.
- The Postgres hint and the Mac setup steps link Homebrew's keg-only `postgresql@18`, so `psql` is on `PATH`.
- The board page's font request carries no `Referer`, so the board's address does not reach the font host.
- Mac runs can keep their record in Postgres, and the board page takes comments on any ticket, delivered to the seat holding it.
