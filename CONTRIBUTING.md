# Contributing

Thanks for helping. Bug reports, fixes, new lineups for other machines and better docs are all welcome.

## Before you start

- For anything bigger than a small fix, open an issue first and say what you want to change and why. It saves you building something that doesn't fit.
- Security problems go through private reporting, as [SECURITY.md](SECURITY.md) describes, never a public issue.

## Running the tests

The scripts use only the Python standard library. The tests need `pytest`:

```
uvx --python 3.14 pytest -q plugins/agent-team/tests plugins/issue-lanes/tests
```

or, with your own environment, `python3 -m pytest -q plugins/agent-team/tests plugins/issue-lanes/tests`.

The Postgres tests make a throwaway cluster with `initdb` in a temp folder, listening on a unix socket only. Without Postgres server binaries on your machine, those tests skip. The tests use fakes for the agent CLIs, cmux, tmux and Tailscale, so they run anywhere.

CI does not run the tests, to save its minutes: run the suite yourself before you open or update a PR.

## Making a change

- Work on a branch and open a pull request against `main`.
- Write a failing test first, then the fix. A bug fix comes with the test that would have caught it.
- Keep scripts standard-library-only, and keep `python3` 3.14 as the floor.
- Keep personal details out of shipped files: no hostnames, tailnet names, home paths or private repo names in lineups, docs or tests. Use `~`, `<repo>` or an example name instead.
- Update the plugin's README when you change a command, flag, setting or file layout, and add a line to [CHANGELOG.md](CHANGELOG.md).
- Bump the plugin's `version` in both its `.claude-plugin/plugin.json` and the root `.claude-plugin/marketplace.json` when a change is released.

## Lineups and rosters

A new lineup for another kind of machine is a good first contribution. Put the machine's description in `host`, keep its models in its own roster file, and check `launch/<setup> --dry-run` prints the tabs you expect.

## Code of conduct

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md). By taking part you agree to it.
