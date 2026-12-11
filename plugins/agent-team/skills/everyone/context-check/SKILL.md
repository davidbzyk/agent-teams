---
name: context-check
description: "Use in a team run, in every seat, before planning a ticket (Stop 1): what to find out first about the ticket, the rulings, the code, what really happens now, what is undecided and what it waits on, with each answer in the plan."
---

# Before you plan, find out

Put each answer in your plan under "What I read", with the file and line. A plan without it gets no
approval, and planning blind is a deduction (`no-context`).

1. **The ticket:** its text, every comment, its last handoff line, any branch already started.
2. **The rulings:** this run's, and the repo rules that apply to the files you'll touch.
3. **The code:** everything that reads or writes what you're changing.
4. **What really happens now:** a log line or a read-only count from the real system. A copy built from
   counts is a model, and the plan says so. No root cause and no dependency patch go into a plan until
   the real number is back; if you have no access, ask for it. Name what the user sees once the symptom
   state changes.
5. **What's undecided:** name the options, your recommendation and why in the Stop 1 plan.
   The orchestrator records the decision and moves on under `orchestrator-loop`, step 1; do not
   block on an ordinary choice. Flag steps that require the person's own action or explicit
   permission so only the remaining step is deferred, with no seat held.
6. **What this waits on:** research or a PR that isn't finished means don't plan yet.
7. **Each changed link or redirect:** name who sees the row, and check that the target admits them.

**While reading:** search first, then read the part you need. Write what you learn in the plan file.
After a compaction, read the plan and the rulings before any code.

**At Stop 2:** planned size and actual size, and each repo rule's check run over the whole diff, with
the command and its output pasted in.
