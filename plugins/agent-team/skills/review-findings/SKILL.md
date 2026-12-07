---
name: review-findings
description: "Use in a team run whenever a PR has review findings to handle: wait for every bot on the head, validate each finding against the code, name its defect class, close nits with a reply, fix every valid finding in one push, and stop for a redesign at the second finding of one class."
---

# Handling a review round

In the run this skill came from, single tickets ran to nine and twelve review rounds; seats pushed
once per thread, committed every nit, and patched one defect class finding by finding while each
patch opened the edge the next round found. This is the way a round goes instead.

1. **Wait for the whole round.** Bots finish minutes apart. Push nothing until every bot has finished
   on your head; the LOW seat watching your PR tells you.
2. **Validate each finding** against the code and the app, not the bot's description. A finding is
   valid when you can name the input that goes wrong. `references/code-quality.md` has how to tell.
3. **Name its defect class** in a few words ("SQL value treated as a clause", "missing negative
   case") and record it: `board.py finding <id> "<class>"`.
4. **At the second finding of one class, stop.** The class is a symptom of a wrong design. The board
   refuses more patches; send the orchestrator a redesign plan instead, and the redesign lands in
   this PR after its ruling.
5. **Nits** (style, naming, wording with no wrong behavior): a one-line reply, close the thread, no
   commit.
6. **Fix every valid finding in one push**, run the tests again after the last edit, then reply on
   each thread with what changed. Never write the finding's disposition into the source as a
   comment.
7. **Ready** only with `board.py ready <pr>`'s output pasted in.

There is no round limit and no follow-up PR for leftover findings: the redesign is what ends a
spiral.
