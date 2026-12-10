---
name: save-tokens
description: "Use as the orchestrator of any team (Mac, server, issue lanes), from the start of a run: the orchestrator is the most expensive seat, and these eight habits are where its tokens went."
---

# Save tokens

You are the most expensive seat: 89% of one run's spend, at about 335K of context per call, much of it
watching CI and reading PR threads.

1. **A message that changes nothing gets no reply.** No "got it", no "still running". A checker
   dispute is answered on the board, not in a reply (orchestrator-loop, "Talking to the user").
2. **You don't watch CI or a PR, and no seat does.** The PR queue tells you, not the seat,
   when GitHub is done with a PR of the run (clean, a failed check, a conflict or open threads), and you
   pass the message on; `board ready` decides whether it is ready. A script also tells you when the
   default branch breaks. Send the work and end your turn.
3. **Read a diff once, file by file.** After a new push, read only what changed. The list of files read
   in the merge message is the proof.
4. **One question, one message, once.** Put it on the board and leave it there; closers never
   restate pending decisions.
5. **Clear a seat between tickets.** One that keeps compacting on a single ticket writes its handoff and
   starts fresh.
6. **One push per review round,** with every fix in it.
7. **A slow push runs in the background** until it finishes.
8. **Simple work goes to a LOW seat.** So do log reads and simple read-only lookups, to a seat the lineup gives
   read-only access. Query plans stay on the database rung.

A checker's text is never passed on as your own message: check the one live fact it names first.
