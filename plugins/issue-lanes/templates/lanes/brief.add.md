## Review threads, on issue lanes

`PR` is `python3 {{pr_round}}`, the lanes' helper for a review round. `PR status <n>` is the PR in at most eight lines; `PR threads <n> --out <file>` lists its unresolved threads; `PR apply <n> <plan.json>` answers and resolves them from a plan of `{"thread_id", "root_comment_id", "body" or "body_file", "resolve"}` entries. A reply carries no attribution line.
