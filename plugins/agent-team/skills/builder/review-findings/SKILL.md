---
name: review-findings
description: "Use in a team run when your PR opens, before its first finding, and at every review round: wait for every bot on the head, validate each finding against the code, name its defect class, close nits with a reply, fix every valid finding in one push, and stop for a redesign at the second finding of one class."
---

# Handling a review round

In the run this skill came from, single tickets ran to nine and twelve review rounds; seats pushed
once per thread, committed every nit, and patched one defect class finding by finding while each
patch opened the edge the next round found. This is the way a round goes instead.

1. **Wait for the whole round.** Bots finish minutes apart. Push nothing and end your turn: the orchestrator sends
   every thread in one message, once every bot has finished on your head. A failed check or a conflict is sent
   as soon as GitHub shows it, with whatever threads are open by then: fix it and push, and the next message
   brings the round on that push. A bot that has not reviewed twenty minutes after the head was committed is
   not waited for, and neither is one whose review says it failed (a usage limit, say). While you wait,
   say which bot you are waiting for.
2. **Validate each finding** against the code and the app, not the bot's description. A finding is
   valid when you can name the input that goes wrong. `references/code-quality.md` has how to tell.
3. **Sweep a wrong claim.** When a valid finding is a wrong claim (in prose, copy, a doc or a comment),
   search the diff and the repo's docs, ADRs, in-app guides and notes for the same claim (`rg` on its key
   words), and fix every hit in the same push. List the search and its hits in the thread reply.
4. **Record its defect class,** every valid finding, the local review's too. `board finding <id>` lists
   the classes this run has used, your ticket's first. Ask "same cause?": if one is, record it by its
   number (`board finding <id> <n>`); if none is, add one with
   `board finding <id> "<class>" --new "<why it's different>"`. Compare each finding's cause with every
   earlier one, the local review's too, whatever the class is called.
5. **At the second finding of one class, stop.** The class is a symptom of a wrong design. The board
   refuses more patches; send the orchestrator a redesign plan instead, and the redesign lands in
   this PR after its ruling. A second finding in the same function is a second finding of one class,
   even under a new class name. At the first valid finding in shared state with several readers, write
   the state-by-reader table and fix every cell in one push.
6. **Nits** (style, naming, wording with no wrong behavior): a one-line reply, close the thread, no
   commit.
7. **Fix every valid finding in one push**, run the tests again after the last edit, then reply on
   each thread with what changed. A test or a note that goes with an invalid-finding answer (the repo
   wants one at the flagged line) waits for the next real fix, never in a push of its own. A
   local-review finding marked important is fixed, or named to the orchestrator, before the push.
8. **A finding that cites a repo rule:** check the whole diff against that rule file once. Text the
   diff moves into a new or renamed file is new lines to the PR's bots. A local-review nit that cites a
   repo rule on it is fixed before the push, never declined as "unchanged from main".
9. **Before the first push,** every number and every "at most", "neither" or "every" in the PR body has
   a command beside it.
10. **Ready** only with `board ready <pr>`'s output pasted in.

There is no round limit and no follow-up PR for leftover findings: the redesign is what ends a
spiral.
