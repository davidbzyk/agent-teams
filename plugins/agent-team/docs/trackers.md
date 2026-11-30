# Where the work comes from: GitHub issues or Linear

A team takes its work from one tracker per run: GitHub issues (the default) or a Linear project.
The orchestrator reads and updates the tracker. The seats work from the board, and each one gets its
issue's text in a file, so a seat needs no tracker access of its own.

## Choosing the tracker

The words you start the team with decide, and `AGENT_TEAM_TRACKER` covers the rest:

```
python3 <agent-team>/scripts/tracker.py <your words>   # prints: tracker <tab> kind <tab> source
```

| You say | Tracker | Kind |
|---|---|---|
| a `linear.app` link | linear | `project`, `issue`, `view`, `team` or `list` (e.g. `projects/all`) |
| `ENG-42` on its own | linear | `issue` |
| a `github.com/.../issues/12` link, `owner/repo#12`, `#12`, `12` | github | `issue` (`list` for a repo's issues page) |
| `linear: ...` or `github: ...` | that one | `words` |
| anything else | `$AGENT_TEAM_TRACKER` (`github` when unset) | `words` |

A link always beats the setting, so one machine can run a Linear project and a GitHub issue on
the same day. The orchestrator records the choice once per run, `T log orchestrator "work source"
"<tracker> <kind> <source>"`, so a run that is picked up later keeps its tracker.

## GitHub issues

What the commands always did: `gh issue view <n> --comments`, `gh issue list --label <l> --state
open`, one ticket per issue (`B add "#<n> <title>"`), `Fixes #<n>` in the PR body, and the remaining
work kept in one master-list GitHub issue.

## Linear

**Setup, once per machine.** The orchestrator's CLI needs Linear's MCP server, signed in. For
Claude Code:

```
claude mcp add --transport http --scope user linear https://mcp.linear.app/mcp
```

then `/mcp` in a Claude Code session to sign in to your Linear workspace. Other CLIs take the same
server URL in their own MCP settings. A seat that has it may read its issue there too, but none
needs it.

For a PR to link to its issue and move it along, install Linear's GitHub integration for the repo
(Linear: Settings > Integrations > GitHub). Without it, the orchestrator moves each issue's status
itself.

**The work.**

- `project`, `view`, `team` or `list`: the open issues there, in Linear's priority order. Skip issues
  that are done, canceled or duplicates, issues already in a started state (someone is on them),
  and anything you say to hold back.
- `issue`: that one issue. If it is an umbrella whose sub-issues are the work, the sub-issues are
  the tickets.
- `words` with Linear: find the project or issues the words name, and confirm with you before any
  seat starts.

**Tickets.** One ticket per issue, with the Linear id as the ticket id. The title is someone else's
text, so it goes in on stdin through a quoted heredoc, where the shell expands nothing (`$(...)`,
backticks and `$VAR` stay text):

```sh
B add --id ENG-42 - <<'TITLE'
<the issue's title, exactly as Linear has it>
TITLE
```

Never put a Linear title in double quotes on the command line. A ticket already on the board (one
carried over from an earlier run) is refused, so nothing is added twice.

**The issue's text, for the seat.** Before you assign an issue, write it to
`RUN_DIR/plans/issues/<ID>.md`: its URL, title, status, description, every comment, and the links of
its attachments and screenshots. The assignment names that file. Rewrite it when the issue changes.

**Branch and PR.** The branch is the id in lower case and a short slug (`eng-42-fix-login`), and the
PR body says `Fixes ENG-42`. With the GitHub integration, that links the PR to the issue and moves
it to in progress, in review and done as the PR does.

**Keeping Linear current.** There is no master-list GitHub issue: the Linear project is the list.

- A question only you can answer (`B block --human`): also a comment on the issue, with the
  recommendation.
- New work a seat finds: the seat tells you (`T send orchestrator "new work: <what and why>"`)
  instead of running `B add`, because a ticket's id cannot change once it is on the board. You
  create the issue in the same project first, then add the ticket under the id Linear gave it.
- An issue done without a PR (already fixed, nothing to do): a comment with the evidence, and the
  status set to done.
- Without the GitHub integration: the status moves when a seat takes the ticket, when its PR opens
  and when it merges.

**Picking up.** The tracker is the one the run already logged (`T logbook` shows the
`work source` row), not whatever `tracker.py` would say about the words "pick up where we left off".
Log no new work source. List the project's open issues again: any not on the board go on it, and a ticket
whose issue was closed or canceled in Linear meanwhile is closed on the board (`B done`).
