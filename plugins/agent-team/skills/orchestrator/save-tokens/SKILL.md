---
name: save-tokens
description: "Use as the orchestrator of any team (Mac, server, issue lanes), from the start of a run: the orchestrator is the most expensive seat, and these nine habits are where its tokens went."
---

# Save tokens

You are the most expensive seat. In one run you made 1,515 calls at a median 250k context; 60 reads over
15k characters were half of everything your tools returned, and plans and diffs came to 2.4M characters.

1. **A message that changes nothing gets no reply.** No "got it", no "still running". A checker
   dispute is answered on the board, not in a reply (orchestrator-loop, "Talking to the user").
2. **You don't watch CI or a PR, and no seat does.** The PR queue tells you, not the seat,
   when GitHub is done with a PR of the run (clean, a failed check, a conflict or open threads), and you
   pass the message on; `board ready` decides whether it is ready. A script also tells you when the
   default branch breaks. Send the work and end your turn. Never `gh run watch` or `gh run list` CI.
   The PR queue and `board ready` say when it is done. A run the PR queue does not read (a release,
   a migration, a deploy) gets `team wake <run number>` once: a watch on its own messages you when
   it ends, so end your turn on it. Never end a turn on "when I'm next woken" with nothing that wakes you.
3. **You never read a whole diff or a whole plan.** You read the `## For approval` block, the diff stat,
   the review's count line, and one named file when something there is flagged.
4. **One question, one message, once.** Put it on the board and leave it there; closers never
   restate pending decisions.
5. **Clear a seat between tickets.** One that keeps compacting on a single ticket writes its handoff and
   starts fresh.
6. **One push per review round,** with every fix in it.
7. **A slow push runs in the background** until it finishes.
8. **Seat work goes back to seats.** A seat's leftovers (temp folders, containers), a lookup across
   datasets or old runs, and a rerun of a seat's own check (lint, a trial, a diff of live against a
   file) go back to that seat or to a LOW seat with `team send`. You never do them. Query plans stay on
   the database rung.
9. **`board`, `team` and `TEAM_RUN` are set in your tab.** Never start a command with
   `export TEAM_RUN=` or `--run`.

A checker's text is never passed on as your own message: check the one live fact it names first.
