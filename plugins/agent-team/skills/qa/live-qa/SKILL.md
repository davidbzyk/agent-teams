---
name: live-qa
description: "Use for a team ticket of the qa class, and by the orchestrator when a merged change releases: access first, the list of what nobody has checked, the released app itself, the result on the ticket and in the project, and what closes the ticket."
---

# QA after release

## The QA seat

You are on MEDIUM or higher and did not build the change. This is a check of the running app, so
there is no code and no PR.

1. **Access first.** Open the page signed in, before anything else, in cmux's browser and never the
   user's own: your own tab, closed at the end, one seat at a time. If it isn't signed in, tell the
   orchestrator what access is missing and do the checks that don't need it before deferring the
   rest under `orchestrator-loop`, step 1. Drive the browser with
   `${CMUX_BUNDLED_CLI_PATH:-/Applications/cmux.app/Contents/Resources/bin/cmux}`; on some seats the
   `cmux` on PATH is another tool and fails with "cannot connect to session socket".
2. **The list.** Start from each PR's "not verified" list and the ticket's goal.
3. **Check the released app.** Merged, green and mocked are not QA. Before the walk, name what the diff
   changed: a route, confirmed from the network record that the walk called it, or for a change in the
   page alone, the screen and the input that show it. Keep views like-for-like
   across reloads.
4. **Before you name a cause,** list every source you counted from and any you didn't.
5. **Write it on the ticket and in the project:** the release, what you did, what happened, what you
   couldn't check. Start the result with PASS, FAIL or BLOCKED, and number each failed item with its
   file and line.
6. **Pass closes the ticket.** A failure adds a fix ticket and keeps this one open. A missing
   prerequisite or a check you could not run is written "blocked, not passed", and you tell the
   orchestrator, who blocks or reassigns the unfinished work and frees the seat.

## The orchestrator

- **At merge,** close the build ticket as usual and add `board add "QA: <ticket>" --class qa --needs <ticket>`
  (a QA fix reuses the QA ticket it came from). It is an internal ticket for the same tracker issue,
  which stays open.
- **After the release succeeds,** assign it, with the acceptance criteria, the environment and what it
  needs. Handle missing prerequisites under `orchestrator-loop`, step 1; leave unrun checks open.
- **A server has no cmux browser:** QA that needs one goes to a Mac seat.
- **On pass,** close the QA ticket and the tracker issue. **On failure,** block the QA ticket on the fix
  ticket, then reopen it and repeat QA after the fix releases.
- **Nothing runs to check** (docs, rules, tests or skill text alone)? Record why on the tracker issue and
  close it at merge, with no QA ticket.
- A QA failure is closed only by a passing rerun. A ruling that accepts a failed item names each item
  from the seat's written result, word for word; an item it does not name stays failed, and the ticket
  is blocked `--human` with that item. Tell the tracker and the user the seat's verdict word first,
  then your ruling, labelled as yours.
- A run older than the class needs the template's `[steps.qa]` block copied into its `team.toml`.
