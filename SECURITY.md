# Security

## Reporting a problem

Please report security problems privately through GitHub: on this repository's **Security** tab, choose **Report a vulnerability**. That opens a private advisory that only the maintainers can see. Do not open a public issue for a security problem.

Include what you found, how to reproduce it, and what an attacker could do with it. You should get a first reply within a week. Fixes go into the latest release only, so check that the problem still happens on `main`.

## What these plugins do on your machine

Knowing these facts helps you decide where to run a team and what to keep out of its reach.

**Agents run without permission prompts.** The shipped rosters start each agent CLI with its prompts off:

| CLI | Flag in the shipped roster |
|---|---|
| Claude Code | `--dangerously-skip-permissions` |
| Codex | `--dangerously-bypass-approvals-and-sandbox` |
| Antigravity | `--dangerously-skip-permissions` |
| Cursor (`cursor-agent`) | `--yolo` |

Every seat's `command` lives in its roster file (`plugins/*/lineups/*-roster.json`) and is yours to edit. The agents run as your user, with your credentials, your `gh` login and your shell environment, in the repo you point them at.

**A seat runs the repo's own code without asking.** It runs the repo's tests, scripts and git hooks as it works, and a Codex seat also runs the repo's own Codex hooks (`.codex/` in the repo) as it starts, without the review Codex would ask for (`hooks/codex` passes `--dangerously-bypass-hook-trust`, since a seat's own Codex home holds no trust). Point a team only at a repo whose committers you trust. A Claude seat also marks the folder it starts in as trusted in your own `~/.claude.json`, as answering yes to Claude Code's trust question does: that trust outlives the run, covers every folder under it (all of your home, for a run started in `~`), and holds for your own Claude sessions there too.

**The board listens on the network.**

- On the Mac, the board server binds to `127.0.0.1` unless the lineup's `board_bind` says otherwise.
- On the Linux server, it binds to the server's Tailscale IPv4 address.
- For issue lanes and alert triage, it binds to the Mac's Tailscale IPv4 address, or `127.0.0.1` without Tailscale. With `store` taken out of their lineup they have no board server: they serve their **whole run folder** read-only on the Tailscale address while the board session runs (`python3 -m http.server --directory <run>`). Briefs, plans, messages and logs in that folder can be read by anyone your tailnet lets reach the Mac. That server does not check the `Host` header, so a web page open in a browser on one of your tailnet devices could use DNS rebinding to read the folder too. Keep secrets out of run folders.

The board server (`board_server.py`) answers only requests whose `Host` is its own address or tailnet name, which blocks DNS rebinding. A comment is accepted only when:

- its `Origin` matches the board's own address,
- the request comes from this machine (on a loopback board), or from a device that belongs to the same Tailscale user who runs the board (checked with `tailscale whois`).

A saved comment is delivered to an agent's prompt, so anyone who can post a comment can instruct that agent. On a loopback board that is any account on the machine: run a team on a Mac nobody else signs in to.

What a reviewer writes on a run's PR is delivered to an agent's prompt too (`plugins/agent-team/scripts/minder.py`), but only from the bots installed on the PR's repo and people with write, maintain or admin access to it. That holds for every repo a run ticket's PR is on, the run's own repo or another, and a seat whose PR it is reads the same reviews itself. A bot can repeat what a stranger wrote, and an agent can still read the whole PR itself with `gh`.

The board page loads its fonts from Google Fonts, so Google sees each viewer's IP address. The font request is sent with no `Referer`, so the board's address does not go with it.

**The run record.** Postgres runs keep tickets, comments and rosters in the database the lineup's `store` names. On the Linux server, `setup-db` installs the Postgres package if needed, then makes a cluster on localhost port 5433 with peer login over the local socket, so no password is stored anywhere. File runs keep them in the run folder. Neither holds credentials, unless an agent writes one into a ticket or message.

## Supported versions

Only the latest release on `main` gets fixes.
