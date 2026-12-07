---
name: database-work
description: "Use for any team ticket of the database class, or any ticket that writes SQL, a migration, a trigger, a lock, a guard on queries, an index or reads a query plan: who may take it, and which reference answers which question, including how to test database behavior when the run allows no test database."
---

# Database work

Database tickets are XHIGH work (`team.toml`'s `database` class). A MEDIUM or LOW seat that finds its
ticket touches migrations, triggers, locking or a query plan hands it up before Stop 1. In the run
this skill came from, database guards and migrations on MEDIUM and LOW seats grew into a five-PR
chain of about 11,700 lines; the one HIGH seat that read these references first measured read-only,
matched results exactly and reported a missed target honestly.

## Before Stop 1

1. Measure first, read-only: run the query, read its plan, count the rows. Never build on a spec's
   claim about the data or the plan.
2. Open the reference for your question (below) and name it in your Stop 1 plan.
3. Plan the test as `references/testing-without-a-database.md` says, when the run has no test
   database.

## Which reference

| Question | Open |
| --- | --- |
| a migration, a backfill, a trigger, quoting a value into SQL, a rebase that moved the migration chain | `references/migrations.md` |
| proving database behavior with no test database | `references/testing-without-a-database.md` |
| which index, why the index is not used, pagination, ORDER BY or GROUP BY, an ORM's N+1 | `references/indexing.md` |
| reading a plan, a slow query, wrong row estimates, join methods, sorts that spill | `references/query-plans.md` |

Open only the one you need. When a question goes past a reference, say so in your plan rather than
answering from memory.

## The fuller books

`indexing.md` and `query-plans.md` are short digests in our own words. The full skills are
`use-the-index-luke` (from Markus Winand's *Use The Index, Luke!*) and `efficient-queries` (from a
PostgreSQL query-tuning book), each made with book-to-skill from a copy of the book you own; they
are syntheses of copyrighted books with no licence that clears redistribution, so they are not
shipped here. Make them with book-to-skill from your own copy of each book; a seat that has them
installed may use them the same way.

## Growing this skill

After a run, the wind-down may add a reference here for a database lesson the team learned, with
the event that taught it.
