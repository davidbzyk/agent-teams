---
name: live-qa
description: "Use for a team ticket of the qa class, and by the orchestrator when a merged change releases: access first, the list of what nobody has checked, the released app itself, the result on the ticket and in the project, and what closes the ticket."
---

# QA after release

## The QA seat

You are on MEDIUM or higher and did not build the change. This is a check of the running app, so
there is no code and no PR.

1. **Access first.** Open the page signed in, before anything else. Use the user's open browser: your
   own tab, theirs left alone, yours closed at the end, one seat at a time. If it isn't signed in,
   block the ticket on the user (`board block <ticket> "<what is missing>" --human`) and do the checks
   that don't need it.
2. **The list.** Start from each PR's "not verified" list and the ticket's goal.
3. **Check the released app.** Merged, green and mocked are not QA.
4. **Before you name a cause,** list every source you counted from and any you didn't.
5. **Write it on the ticket and in the project:** the release, what you did, what happened, what you
   couldn't check.
6. **Pass closes the ticket.** A failure adds a fix ticket and keeps this one open; a missing
   prerequisite or a check you could not run blocks it.

## The orchestrator

- **At merge,** close the build ticket as usual and add `board add "QA: <ticket>" --class qa --needs <ticket>`
  (a QA fix reuses the QA ticket it came from). It is an internal ticket for the same tracker issue,
  which stays open.
- **After the release succeeds,** assign it, with the acceptance criteria, the environment and what it
  needs. Ask the user at once for anything missing.
- **A server has no user's browser:** QA that needs one goes to a Mac seat.
- **On pass,** close the QA ticket and the tracker issue. **On failure,** block the QA ticket on the fix
  ticket, then reopen it and repeat QA after the fix releases.
- **Nothing runs to check** (docs, rules, tests or skill text alone)? Record why on the tracker issue and
  close it at merge, with no QA ticket.
- A run older than the class needs the template's `[steps.qa]` block copied into its `team.toml`.
