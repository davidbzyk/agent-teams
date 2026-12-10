## On issue lanes

`PR` is `python3 {{pr_round}}`, the lanes' helper for a review round. `PR status <n>` is the PR in at most eight lines; `PR threads <n> --out <file>` lists its unresolved threads; `PR apply <n> <plan.json>` answers and resolves them from a plan of `{"thread_id", "root_comment_id", "body" or "body_file", "resolve"}` entries. A reply carries no attribution line.

### This Mac's limits

- Test gates run one at a time on this Mac: use the repo's serial or single-worker setting when it has one.
- Only the lane holding the UI token starts web or API servers or drives the screen; on lanes this replaces the leave above to start a local server without asking. Ask for it (`team send orchestrator "need the UI token for #<n>" --from <seat>`), use the ports the reply names, and hand it back when your page walk is done.
- When you report done, nothing you started is still running: no server, pytest or watcher.
- Scratch files go in a folder named for your lane, never loose in a shared folder.
