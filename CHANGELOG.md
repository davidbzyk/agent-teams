# Changelog

All notable changes to the plugins in this repository. Versions are per plugin.

## Unreleased

- **The orchestrator gets the whole of a review, from people who can push.** Review text was cut at 1500 characters, only the last three comments of a thread were passed on (so in a long thread the original finding never arrived), and text from any member or collaborator of the repo went through, though either can be read-only on an organization's repo. The text now goes through whole, every comment of the thread in order, and only from bots and from people with admin, maintain or write access (one permission read per author per message; a read GitHub refuses counts as no).

- **The PR queue reads its repo again at each round.** The watcher found the repo once at its start and kept it for its whole life, so a run whose folder moved kept watching the old repo. It is found again every minute, and a repo it cannot find is reported in the log and tried again, not fatal.
- **A search of the whole disk or home folder through a shell glob is refused.** `grep -rn x /[a-z]*`, `rg x ~/?*` or `rg x /{usr,etc}` got past the team guard, which looked for a folder of that literal name and found none. A search path with `*`, `?`, `[` or `{` in it now counts as the folder above its first globbed part, so `/[a-z]*` is `/` and refused, and `src/*` is `src` and passes.

- **`git push --prune` counts as a deletion.** With `--all`, with no refspec, or with a refspec pattern that takes in main, it could delete the remote's main branch and the guard let it through; now it is refused there as a forced push to main is.

- **`<>` counts as a write.** `printf x <> /dev/sda` opens the disk to write, but the guard read `<>` as a read and let it through; it is now refused like `>`.

- **A cut-off encrypted private key is hidden.** A PEM key whose start has `Proc-Type:` and `DEK-Info:` lines, cut off before its END line, was shown to the model whole; it is now hidden like any other cut-off key.

- **A Codex seat's hidden tool result keeps its other fields.** Codex gets a result with a secret in it as a message, and that message kept only the result's text, dropping its exit code, `isError` and the rest. A result that is not plain text is now sent as JSON, secrets still hidden.

- **A large tool result no longer stops a Pi seat's secrets hook.** Pi ran each hook with Node's 1 MiB output limit, so a result past it killed the hook and Pi kept the result with its secrets in it. The hook's output now has no limit.
- **A seat refused a board command for a ticket not its own holds nobody.** `drop`, `put`, `block`, `done` and `note --pr` checked for a server left running before checking who asked, so the ticket's seat was held, and the orchestrator told, for a command that was then refused. Who may act is checked first; `note --pr` from anyone else is only a note.
- **A PR whose seat's tab is closed comes before new work.** `board take` counted a seat as still on its PR while the seat was in the roster; issue lanes keep a closed lane there. When the open tabs can be read, only a seat in an open tab (renamed or not) is on its PR.
- **`board take` with no ID carries on with the PR of the ticket it picks.** The PR gate ran before the ticket was picked, so a reopened ticket's own PR stopped the seat that was about to take it.
- **A skill counts as read only when the file read is that skill.** `cat` of a missing `<skill>/SKILL.md`, or of a repo's own skill of the same name, lifted the skills hold. The file must be there, in the folder the command runs in (after any `cd`), and hold the plugin skill's bytes; a CLI's own copy of the plugin still counts.
- **A slow GitHub no longer runs the Stop hook past its time.** Its PR check could make several `gh` calls of up to 60 s each, while every CLI gives the hook 30 s. The check now stops after 20 s and lets the seat stop.
- **A seat with no ticket is told when the skills hold starts.** It was told a hook refused its edits until it read its skills, while nothing held it; it is now told the hold starts once it takes a ticket.
- **The second AI judges a claim with its evidence.** A part of the session with only tool results was skipped before it was added to what the first reader sees, so the next claim was judged without them. And the first reader saw only the last 60,000 characters of the earlier session; it now gets what the measured 900,000-character bound leaves room for.
- **A server reconnect with no directory keeps the run's repo.** `cmux-orchestra-start-agents` with no directory (the Mac's reconnect) wrote the home folder as the run's `dir`, which the PR queue reads as the repo. Without a directory the run keeps the `dir` it has.
- **A refusal stands when the orchestrator can't be told.** When the message to the orchestrator could not start, the rule raised an error instead of refusing, and the hook read that as an unreadable board and allowed the call. It now prints a warning and refuses.
- **A `board ran` that ends after its ticket was reopened is not recorded.** Its result went on the new attempt, which then passed without its own run. A run whose ticket was reopened or moved to another worktree while it ran is refused; run it again.
- **Pi seats load the hooks when their command has a `--`.** `-e <extension>` was appended at the end, so after a `--` it became prompt text. It now goes right after the program word.

- **A team's PR queue watches only its own tickets' PRs.** Teams that share a repo each read every PR in it, so each orchestrator was told about the other teams' PRs, marked "on no ticket", from its first minute. A PR is watched once its number is on one of the run's tickets, and still after the ticket's worktree is removed: a ticket now records its worktree's repo, and then that repo and the ticket's branch must be the PR's. A ticket recorded before this has no repo, so its PR goes unwatched once its worktree is removed, as before.

- **The server guide says to install and update the plugins on the server.** Claude Code and Grok seats there take their hooks and skills from the installed plugin, so pulling the clone alone left them on an older guard.

- **The board's Needs attention list is last, and shows five rows.** It moved from the top of the page to below Activity; its heading counts the rows, and past five the list scrolls inside its box, keeping its place across the page's reloads. The markdown board keeps it near the top for the orchestrator.

## agent-team 0.11.0 and issue-lanes 0.5.1

- **The PR queue is watched by a hook, and the orchestrator is told.** `hooks/pr_queue.py`, started with every run (orchestra and lanes), reads the repo's open PRs once a minute: `TEAM_REPO=OWNER/NAME`, else the repo the run was started in. Each PR of the repo's own people that GitHub is done with at its head goes in the board's new "Clear on GitHub" column with the time, and the orchestrator gets one message per row, with the open threads' text: a new row when the head, the state or the open threads change. Seats no longer hear about their PRs from the minder: the orchestrator passes the message on. Over ssh, `TEAM_REPO` on the Mac is passed to the seats' host.

- **A run's `agents.json` saved with a BOM is read.** The file store reads it as `team send` does.

## agent-team 0.10.0 and issue-lanes 0.5.0

**In short**

| Before | Now |
| --- | --- |
| Seats were told the rules and could ignore them | A seat that breaks one can't commit, push or move on until it fixes it, and the board shows it in red |
| A seat could leave its PR and start another ticket | It finishes its own PR first |
| "Done" meant the seat said so | Someone has to run it and record the run |
| Servers were left up | A ticket can't be handed back with its server running |
| Nobody checked what a seat claimed | A second AI does. Each mistake is a clear warning to the seat, in red on the board until the seat answers it or its ticket is done |
| A new session made the old mistakes again | It starts with a list of what the team has already got wrong, your own corrections included |
| A seat with prompts off could delete any folder | It deletes folders only in a git worktree |
| A seat could slow the machine with a search of the whole disk | It is told to search its worktree |
| Issue lanes and alert triage kept their record in files, with no comments on their board | Theirs is in Postgres too, as the other Mac teams' is |
| Seats spent tokens watching PRs | A script watches them all, and messages a seat only when its PR has news |
| A seat could end its turn with its PR broken | It is sent back to finish |
| A seat could merge anything | Its `gh pr merge` needs a commit that passed `board ready` |
| Keys could show up in a seat's output | In Claude Code, Codex and Pi they are hidden before the model reads them |
| Only Claude seats had hooks | Every CLI does: Claude, Codex, Grok, Antigravity and Pi |
| Every review round cost the same | Each round has a cause, and only a seat's own mistakes lower its grade |
| One grade for all time | This run's grade beside it, and mistakes a seat repeats |
| A cleared seat lost its place | A handoff line on each ticket tells the next seat where it stands |
| Giving out work took several messages | One command checks the seat, clears it and sends the ticket |

**In full**

- Holds. A seat that breaks a rule is stopped until it fixes it, and the board page says so in red, under a new "Needs attention" at the top (with questions waiting on the person, PRs nobody is on, PRs on five or more review rounds, and free seats beside ready tickets). The rules: read your ticket's skills before you edit, commit, push, open or merge a PR; finish your own PR before another ticket; no `done` or `ready` on a PR without a real run (`board.py ran <id> <command>`, or the orchestrator's `norun <id> "<why>"`); no server left up in the worktree. The orchestrator or the person stops a seat with `board.py hold <seat> "<why>"` and ends it with `release`; only the person releases the orchestrator.
- A PR that needs work and has no seat on it comes before any new ticket.
- Every CLI's seats get the plugin's hooks: Codex, Antigravity and Pi on their launch line, Grok (`cursor-agent`) with the Claude Code plugin. A session is told its seat, who leads, its ticket and which skills to read when it starts (not in Grok, which takes no message there). Tried in real Claude Code and Codex sessions; not yet in Grok, Antigravity or Pi.
- A second AI (`scripts/checker.py`) checks what a seat said against what it ran, in the background, when it ships something or ends its turn. Each mistake is recorded, shown in red under "Needs attention", counted on the seat's card and sent to the seat, which is sent back, once, when it ends a turn (after the one the check started in) before it runs `board.py answer <n> "<what it did>"`; the same kind again goes to the orchestrator too. `board.py wrong <n> "<why>"` strikes a wrong call. Haiku finds them and Sonnet doubts each one, on the user's own Claude login, with the list in `skills/mistakes.toml`.
- The second AI also records each time the person or the orchestrator had to correct a seat. A session that starts, or is cleared or compacted, is told what the team has got wrong, in this run or (with Postgres) an earlier one: a line for each kind.
- In a team run a hook refuses, in every CLI, deleting a folder that is not in a git worktree; a forced push to main or master, or deleting it; writing over a disk; reading a private key; and a search of the home folder or above, or with `grep -r` or `find` of a checkout that has worktrees in it.
- Issue lanes and alert triage keep their record in Postgres, in the Mac team's database (`launch/mac --setup-db` makes it), so what is flagged there is kept, and their board is the live one, with comments, at `/` instead of `/board.html`. Their whole run folder is no longer served. A run already on files is left as it is: `--fresh` starts one on Postgres.
- Seats use cmux's browser and computer use only, never the user's own browsers. A Codex seat starts with its own browser and computer-use plugins off.
- The opening ping gives each seat the command to answer with.
- `scripts/minder.py` watches the run's PRs, with no AI: one GitHub query a minute, and a message to the seat whose PR has news. A review round is one message, once every bot has finished. Only words from the repo's people and its installed bots are passed on. No seat watches PRs any more; the lanes' `watch` seat keeps the machine and the board.
- A seat about to end its turn is sent back, once, while its PR has open threads, a conflict or failing checks, or a server of its own is up on a ticket in review.
- `gh pr merge` is refused unless `board.py ready` passed at the commit named with `--match-head-commit`.
- Keys, tokens and passwords in a tool's result are hidden before the model reads it (not in Antigravity or Grok, whose hooks cannot change a result, nor in what a failed command printed in Claude Code).
- `team.py send` exits 3, not 1, when the message went and the seat was not seen to take it.
- `board.py ran` runs its line with `pipefail`, so `tests | tail` fails when the tests do.
- `board.py take <id>` by the seat that already holds it prints the ticket again. It was refused with "put it back first", and a seat did.
- Review rounds are recorded with their cause. `board.py round <ticket> fix|spec|rebase|note|repeat "<line>"` (orchestrator or the person) saves the PR, its head, the seat and the model; only `fix` rounds of the credited seat lower a grade, and a round on GitHub that nobody recorded costs what it did before. The cards show one line per PR with its rounds and causes, this run's grade apart from all time, and a defect class a seat has had on two or more tickets; `board.py cards` lists the PRs with rounds missing.
- `board.py handoff <ticket> "<line>"` records where a ticket stands, shown under it and to the next seat that takes it. Alone it prints the text of the project's "Pick up here" issue and names started tickets with no handoff; `--seat` prints a seat's history in the run.
- `team.py assign <seat> <ticket>` makes `board.py take`'s checks, shows the class and rung, clears the seat, and sends one message with the brief, the ticket and its skills. `team.py send --log "<event>"` sends and logs, or does neither.
- `board.py finding <ticket>` lists the run's defect classes; a seat picks one by number or adds one with `--new "<why>"`, so one cause no longer gets three names and misses the stop.
- `board.py reopen` needs a why, and costs the grade only with `--defect` (a reopen from before this stays an F). A ticket in review can be blocked by its owner or a chief. `note --pr` from the holder or a chief moves the ticket to review. `take <ticket>` by name starts a ticket on top of one in review with a PR (never a `qa` ticket).
- Skills are in folders by who reads them (`everyone`, `builder`, `qa`, `research`, `orchestrator`), listed in `skills/roles.toml`; `board.py take` names a ticket's. New: `orchestrator-loop`, `report-cards`, `save-tokens`, `context-check`, `live-qa`. The brief is rewritten, with "In a team run, these win" for clashes with a repo's or a CLI's own rules.
- `bin/board` and `bin/team` run the scripts on Python 3.14 or newer whatever the seat's own `python3` is. New runs' briefs name them.
- `team.toml` takes `review_commands`, one per CLI.
- The live board restarts itself when the plugin's scripts change. It used to serve the code it started with until someone restarted it.
- A Claude seat's session is named `<run>-<seat>`, so a resume list tells two runs' seats apart.
- `team.py` reads an Antigravity seat as busy whenever its spinner is up (`Reading file...` read as idle), and sends to its empty prompt with cmux's `--force`, since cmux can take that prompt for an open dialog.
- Released changes get independent QA on the running app by a MEDIUM-or-higher seat that did not build them. Build tickets close at merge; separate QA tickets and tracker issues stay open until QA passes, with failures fixed and rechecked and unverified checks recorded. Work with nothing running to check closes at merge with a reason. The team asks for QA prerequisites at planning time.

- `board.py ready` reads check runs and mergeability. A PR that conflicts with its base branch is not ready, and one GitHub has not worked out yet says so. Any check run still queued or running at the head holds the PR, whoever owns it: before, a bot that had not posted yet was not waited on, so a head read as finished while its review was running. A review bot whose runs all ended skipped or neutral (out of credits, rate limited) prints as "did not review: <the run's title>" and no longer holds every PR for good, as long as another bot did review the head; when none did, each one that declined is a reason, so a head nobody reviewed is never ready on its own. `--without <bot>`, repeatable, is the explicit override: it clears the reason of each bot it names, and "no review bot has reported on it" when it names a bot that only commented. It prints the bot with its newest comment's first line, refuses a name that is not a bot on the PR, and leaves its open threads counted
- `board.py ready` counts a review that found nothing. A review bot that finds nothing leaves no GitHub review, only a summary comment that names no commit, so once it had posted a finding on a PR a later clean pass read as "has not reviewed the head" for good. A bot with no summary state and no review on the head now counts when its check suites say so: the head commit's own suites of the bot's app (its login is the app's slug) that GitHub matches to this PR have all succeeded or been skipped (a run for another PR on the same commit is no evidence), and every workflow of that app that ran (was not skipped) on the commit the bot last reviewed succeeded on the head too, so a review workflow that failed there on findings cannot go missing now. A run still going, a failed or neutral one, no run at all, a pass only on an older head, and an older commit with nothing readable all still refuse, and no bot or workflow is named in the code. `ready` makes one more GraphQL read, of that older commit's suites, for each such bot, and stops with an error when the PR's head moves between the pages it reads.
- The board shows a seat's ticket in review instead of "free". A seat with no taken ticket that owns a ticket in review, whose PR is not recorded as merged, shows that ticket in the Now column with "in review" and the age of its last note, in both `board.md` and the page (the newest note wins when it owns several). A taken ticket still wins, and the row is never marked quiet. Display only: take, put, reassign and the grades are unchanged, and the seat may still take a ticket. A running board server needs a restart to pick this up.
- `team.py clear` finishes the menu a harness's clear command opens. Codex 0.174.0's `/new` asks where the new conversation runs, and Antigravity's `/clear` opens its command list, where cmux refuses the Enter into the dialog: `clear` printed "cleared" with the Codex seat stuck at the menu, and exited 2 with `/clear` left in the prompt for agy. After its Enter, `clear` now reads the screen once. When the menu ends the screen with the row Enter picks highlighted (Codex `1. Use current Git worktree`, agy `/clear` alone in the prompt and first), it presses Enter once more (`send-key --force` over cmux) and reads again. Another row highlighted, the menu above other output, or the menu still up after that Enter presses nothing more and exits 1 with "did not finish". A harness with no row in `CLEAR_MENU` is typed to as before, and tmux and cmux-tui get the same step.

## agent-team 0.9.2 and issue-lanes 0.4.1

- A run can name its own review command. `review_command` in the run's `team.toml` is a shell command that `review.py <id>` runs in the ticket's worktree in place of the built-in Sonnet review, so a repo whose pre-push hook wants the receipt its own review command writes gets it without a second review. It is sent no diff; one per ticket, `--again`, the board note on exit 0 and the built-in review when the key is unset are unchanged. The three briefs say so.

## agent-team 0.9.1

- A run's watcher no longer takes the workspace of a newer run. When a run's workspace was closed and a second run opened one with the same title, the first run's watcher found the second's by title and moved all its seats to the first run. The title fallback now skips any open workspace whose cmux id another run of the team recorded in its roster (`store.other_workspace_ids()`, from Postgres or from the other run folders' `agents.json`); a workspace that was only renumbered, with an id nobody recorded, is still found by its title. `up` writes a new workspace into its roster as soon as cmux has created it, before it waits for the tabs, so no watcher can take it by its title in that wait.
- A watcher ends by itself when its own workspace is not open and another run of the team has the open one with its title (it logs that to `locks/watch.log`). `up` starts a watcher again for the next run, and a cmux restart, which shows an empty or renumbered tree, never ends one.
- Every script runs the app's own cmux binary (`$CMUX_BUNDLED_CLI_PATH`, which cmux sets in every surface) unless `$TEAM_CMUX` or `$ORCHESTRA_CMUX` names one, so an older cmux install ahead of the app's on a seat's `PATH` no longer makes `team.py send` report "pane is missing" on that seat only. `team.cmux_base()` is the one place that decides.
- `board.py grade --deduct --for <seat>` charges the model that seat ran when it got the ticket, so restarting the seat on another model no longer moves the deduction to that model's card.

## agent-team 0.9.0 and issue-lanes 0.4.0

- Rungs in every lineup, the top one renamed from MAX to XHIGH. Each lineup's `rungs` lists Opus, Neon and Sol on XHIGH and HIGH, where the effort a seat launches at picks (xhigh or max is XHIGH, below is HIGH), and every other seat once (MEDIUM Sonnet, Terra, DeepSeek, Grok and Hydrogen, LOW Haiku and Luna), and `team.toml`'s step classes (research, mechanical, build, hard, database, review, ruling) each need a rung. The ladder moved to `docs/tiering.md`, shared by every team. `board.py take` refuses a class above the seat's rung and the first-ready pick skips one; a higher rung may take a lower class. Seats are tried only at or below their rung, and move rungs only between runs, by the user. `add`, `note` and `import-epic` record a ticket's `--class`; specs carry `class` and an estimated `size`, and `import-epic` warns on a spec over `max_pr_lines` (1,500 in the template).
- The seat that runs Grok 4.7 through `cursor-agent` is named `grok` in every lineup and roster (was `cursor`).
- The defect-class stop. `board.py finding <id> "<class>"` records a valid review finding's defect class, named by the model; at the second finding of one class the ticket is stopped, and `take`, `finding`, `ready` and a push to its branch are refused until `board.py ruling <id> redesign "<what changes>"`. No round limit and no follow-up PR for leftover findings (AGENTS.md rule 5 too).
- `board.py ready <pr>` reads the PR's head, every page of its review threads, reviews and comments, whether every review bot finished at the head (a bot's summary state, else a review on the head commit; no reviewer is not ready), its checks and the default branch's checks, and says what is not ready; a PR whose ticket waits on an unfinished regression audit is not ready either. `board.py size <id>` counts changed lines outside tests and lockfiles against `max_pr_lines`. `board.py reassign <id> <seat> "<why>"` moves a ticket, one in review with its PR; the seat that held it or put it in review scores an F for the attempt, and an open ticket gets the checks `take` makes (its `needs` done, outside PRs merged). A model card charges each judged deduction to the attempt it names, so two seats on one model keep their own grades.
- Grades are measured, then judged: `report-cards.md` is a strict rubric with deduction codes, `board.py grade <id> "<event>" --deduct <code>` takes points off a ticket's grade (an automatic-F code makes it 0), and the orchestrator has its own card (`--for orchestrator`).
- A PreToolUse hook (`hooks/hooks.json`) acts only in a team run (`TEAM_RUN` set): it refuses the Agent, Task and Workflow tools, Bash commands that start a headless agent CLI (read as the shell reads it, so one in quotes, a comment or a here-document is text, and one handed to `bash -c`, `eval` or a wrapper such as `timeout` is not), and a push from a stopped ticket's branch. `scripts/review.py <id>` is the one local Sonnet review per ticket, before the first push. Every roster starts Claude seats with `--disallowedTools Agent,Workflow` and Codex seats with `-c agents.enabled=false`.
- A team started by `launch/server` gets the shared run files (`team.toml`, `brief.md`, `report-cards.md`), as the Mac teams do, so its rungs are enforced; a lineup's own `templates` still replace a file of the same name.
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
