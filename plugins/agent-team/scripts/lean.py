#!/usr/bin/env python3
"""Start a seat's CLI lean, as a Rex lane starts every agent in a fresh home:
  lean.py COMMAND...   (bin/lean, which a team run puts in front of each seat's command)

A lean seat loads the agent-team plugin, the Linear MCP server and the repo's own instruction files and
skills: none of your other plugins, skills, hooks, memory, instruction files or MCP servers. It keeps
the CLI's own system prompt, your login (linked to yours, never copied: a copied refresh token can sign
you out when either side refreshes it), its session logs where they are written today, and every word
of the seat's command. Each CLI's files are made at each start in the seat's own home beside the run
(proxy.homes_of), never in it. bin/proxied, when it runs first, made Grok's and pi's homes: they are
kept. With no TEAM_RUN or TEAM_SEAT, or a home that cannot be made, the command starts as it is."""

import json
import os
import subprocess
import sys
from pathlib import Path

import proxy

LINEAR = "https://mcp.linear.app/mcp"
PLUGIN = Path(__file__).resolve().parents[1]
NAME = "agent-team"
# An agy or Codex seat's HOME is a mirror of yours, so the team's code finds your own home here (owner_home)
OWNER = "TEAM_OWNER_HOME"


def owner_home() -> Path:
    """Your own home, which an agy or Codex seat's HOME is not: its HOME mirrors yours by links."""
    return Path(os.environ.get(OWNER) or Path.home())


def link(at: Path, to: Path) -> None:
    """`at` a link to your `to`; a file in its place (a CLI can write its login over the link) goes."""
    if at.is_dir() and not at.is_symlink():
        return
    at.parent.mkdir(parents=True, exist_ok=True)
    at.unlink(missing_ok=True)
    at.symlink_to(to)


def mirror(at: Path, kept_out: tuple[str, ...]) -> Path:
    """`at`, a mirror of your home made of links but for `kept_out`, as HOME for a CLI that reads there
    what it has no flag or variable to move. A folder of its own in the seat home: a seat that ran one
    CLI can run another, whose files would otherwise be made through the mirror's links, in yours."""
    owner = owner_home()
    at.mkdir(parents=True, exist_ok=True)
    for p in owner.iterdir():
        if p.name in kept_out and (at / p.name).is_symlink():  # linked by an older mirror
            (at / p.name).unlink()
        elif p.name not in kept_out and not os.path.lexists(at / p.name):
            (at / p.name).symlink_to(p)
    return at


def team_skills(into: Path) -> None:
    """A link in `into` to each of the team plugin's skill folders, as a Rex lane's image makes in
    ~/.agents/skills: Codex, agy and pi load no Claude plugin, so this is how they get its skills."""
    for d in (into.parent, into):  # the seat's own folders, never a link into yours, whose links would go
        if d.is_symlink():
            d.unlink()
    into.mkdir(parents=True, exist_ok=True)
    skills = {s.parent.name: s.parent for s in (*PLUGIN.glob("skills/*/SKILL.md"), *PLUGIN.glob("skills/*/*/SKILL.md"))}
    for old in into.iterdir():  # a skill the plugin no longer has
        if old.is_symlink() and old.name not in skills:
            old.unlink()
    for name, folder in skills.items():
        link(into / name, folder)


def toml_list(items: list[str]) -> str:
    return "[" + ", ".join(proxy.toml_str(i) for i in items) + "]"


# Settings of yours that change what a seat keeps and how it writes, not what it loads. Without
# cleanupPeriodDays, an older Claude Code could delete transcripts older than 30 days.
CLAUDE_KEPT = ("env", "attribution", "includeCoAuthoredBy", "cleanupPeriodDays", "autoCompactWindow")


def claude(argv: list[str], at: int, env: dict[str, str], home: Path) -> None:
    """Your project settings alone, the team plugin and Linear by flags; your Keychain login and your
    ~/.claude/projects logs as they are. Appended here, not on the launch line, which macOS cuts at
    1,024 typed characters."""
    yours = Path(env.get("CLAUDE_CONFIG_DIR") or owner_home() / ".claude")
    own = proxy.own_json(yours / "settings.json")
    kept = {k: own[k] for k in CLAUDE_KEPT if k in own}
    # skipDangerousModePermissionPrompt: without it an interactive start stops on the bypass warning.
    # claudeMdExcludes: in a repo under your home, Claude Code still reads your CLAUDE.md, whatever
    # --setting-sources says
    lean = {"skipDangerousModePermissionPrompt": True, "autoMemoryEnabled": False,
            "claudeMdExcludes": [str(yours / "CLAUDE.md"), str(yours / "rules" / "**")],
            "env": {**(kept.get("env") if isinstance(kept.get("env"), dict) else {}),
                    "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}}  # fmt: skip
    home.mkdir(parents=True, exist_ok=True)
    settings, mcp = home / "claude-settings.json", home / "claude-mcp.json"
    proxy.put(settings, json.dumps(kept | lean) + "\n", 0o600)  # only you can read it: your env can hold keys
    # named linear as yours is, so your Linear sign-in is the one used
    proxy.put(mcp, json.dumps({"mcpServers": {"linear": {"type": "http", "url": LINEAR}}}) + "\n")
    # --mcp-config takes every word after it: it goes last
    argv += ["--setting-sources", "project", "--settings", str(settings), "--plugin-dir", str(PLUGIN),
             "--strict-mcp-config", "--mcp-config", str(mcp)]  # fmt: skip


CODEX = f"""check_for_update_on_startup = false

[features]
apps = false
plugins = false
memories = false

[notice]
hide_full_access_warning = true

[mcp_servers.linear]
url = {proxy.toml_str(LINEAR)}
"""


def repo_roots(cwd: str) -> list[str]:
    """The worktree the seat starts in and the checkout that owns it, which Codex asks to trust."""
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel", "--path-format=absolute",
                              "--git-common-dir"], capture_output=True, text=True, timeout=10).stdout.splitlines()  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        out = []
    if len(out) != 2:
        return [cwd]
    common = Path(out[1])
    return [out[0], *([str(common.parent)] if common.name == ".git" and str(common.parent) != out[0] else [])]


def codex(argv: list[str], at: int, env: dict[str, str], home: Path) -> None:
    """Its own CODEX_HOME: the lean config, the team's skills, and links to your login and your sessions
    folder. Its own HOME is a mirror of yours without .agents: Codex reads your ~/.agents/skills whatever
    its config says, and a scan of a large one stops at Codex's limit with the team's skills unread.
    The commands it runs get your HOME."""
    own = Path(env.get("CODEX_HOME") or owner_home() / ".codex")
    mine = home / ".codex"
    mine.mkdir(parents=True, exist_ok=True)
    for name in ("auth.json", "auth.json.lock", "auth.lock", ".credentials.json", "sessions"):
        if (own / name).exists():
            link(mine / name, own / name)
    text = CODEX + "".join(f'\n[projects.{proxy.toml_str(r)}]\ntrust_level = "trusted"\n' for r in repo_roots(os.getcwd()))
    # what it runs gets your HOME back: git reads ~ in an includeIf "gitdir:~/..." from HOME, as every tool does
    text += f"\n[shell_environment_policy.set]\nHOME = {proxy.toml_str(str(owner_home()))}\n"
    proxy.put(mine / "config.toml", text)
    team_skills(mine / "skills")
    env |= {"CODEX_HOME": str(mine), OWNER: str(owner_home()), "HOME": str(mirror(home / "codex", (".agents",)))}


def agy(argv: list[str], at: int, env: dict[str, str], home: Path) -> None:
    """agy has no flag or variable for its config folder, so its HOME is a mirror of yours, but for
    .agents, whose skills/ holds the team's skills alone, and .gemini, which holds a link to your
    antigravity-cli folder (login, Linear sign-in, settings, session logs) and Linear alone."""
    owner, home = owner_home(), mirror(home / "agy", (".agents", ".gemini"))
    gemini = home / ".gemini"
    (gemini / "config").mkdir(parents=True, exist_ok=True)
    # made if agy never ran as you, as agy makes it: its session logs are found there (ending.log_of)
    (owner / ".gemini" / "antigravity-cli").mkdir(parents=True, exist_ok=True)
    link(gemini / "antigravity-cli", owner / ".gemini" / "antigravity-cli")
    team_skills(home / ".agents" / "skills")
    mcp = {"mcpServers": {"linear": {"serverUrl": LINEAR}}}
    proxy.put(gemini / "config" / "mcp_config.json", json.dumps(mcp) + "\n")
    env |= {"HOME": str(home), OWNER: str(owner)}


GROK = f"""[cli]
auto_update = false

[workflows]
enabled = false

[subagents]
enabled = false
{"".join(f'''
[compat.{c}]
skills = false
mcps = false
hooks = false
agents = false
rules = false
''' for c in ("claude", "cursor"))}
[mcp_servers.linear]
url = {proxy.toml_str(LINEAR)}
"""


def claude_plugins(owner: Path) -> list[str]:
    """The plugins your Claude settings turn on but the team's: Grok loads them from ~/.claude/plugins
    whatever its compat cells say."""
    names = set()
    for f in ("settings.json", "settings.local.json"):
        on = proxy.own_json(owner / ".claude" / f).get("enabledPlugins")
        names |= {k.split("@", 1)[0] for k, v in on.items() if v is True} if isinstance(on, dict) else set()
    return sorted(names - {NAME})


def grok(argv: list[str], at: int, env: dict[str, str], home: Path) -> None:
    """Its own GROK_HOME: the proxy's model table when it wrote one, then the lean settings, your skill
    folders ignored, and the team plugin alone. Off the proxy, your login and session folders are links."""
    owner = owner_home()
    mine = home / ".grok"
    proxied = env.get("GROK_HOME") == str(mine)
    own = owner / ".grok" if proxied else Path(env.get("GROK_HOME") or owner / ".grok")
    mine.mkdir(parents=True, exist_ok=True)
    config = mine / "config.toml"
    models = config.read_text() + "\n" if proxied and config.is_file() else ""
    ignore = [str(owner / d / s) for d in (".agents", ".claude", ".cursor") for s in ("skills", "commands")]
    for d in (owner / ".agents" / "skills", owner / ".agents" / "commands"):
        # Grok matches an ignore by the path a skill resolves to: each link's target too
        ignore += [str(p.resolve()) for p in sorted(d.iterdir()) if p.is_symlink()] if d.is_dir() else []
    lean = (f"\n[skills]\nignore = {toml_list(ignore)}\n"
            f"\n[plugins]\nenabled = {toml_list([NAME])}\ndisabled = {toml_list(claude_plugins(owner))}\n")  # fmt: skip
    # in the home's own plugins/, which outranks the copy your Claude settings name
    link(mine / "plugins" / NAME, PLUGIN)
    proxy.put(config, models + GROK + lean)
    if not proxied:  # never mcp-auth.json: Grok writes a file over that link
        for name in ("auth.json", "agent-host/projects", "agent-host/sessions"):
            if (own / name).exists():
                link(mine / name, own / name)
        env["GROK_HOME"] = str(mine)


# A Rex lane's home/.pi/agent/settings.json, less its compaction, which comes from yours. "!**" drops
# your skills (~/.agents/skills) and keeps the repo's; --no-skills would drop both
LEAN_PI = {"defaultProjectTrust": "always", "quietStartup": True, "skills": ["!**"]}


def pi(argv: list[str], at: int, env: dict[str, str], home: Path) -> None:
    """Its agent folder (the one the proxy made, else the seat's own): the lean settings, Linear, and
    a link to your Linear sign-in even before you have one, so one sign-in serves every seat. Off
    the proxy, your login and models are links, and its sessions stay in yours."""
    yours = owner_home() / ".pi" / "agent"
    mine = home / ".pi" / "agent"
    proxied = env.get("PI_CODING_AGENT_DIR") == str(mine)
    own = Path(env.get("PI_CODING_AGENT_DIR") or yours)
    if proxied:  # the seat's folder now: yours is the one holding your sessions (proxy.pi_dirs)
        sessions = env.get("PI_CODING_AGENT_SESSION_DIR")
        own = Path(sessions).parents[1] if sessions else yours
    mine.mkdir(parents=True, exist_ok=True)
    compaction = proxy.own_json(own / "settings.json").get("compaction")
    team_skills(mine / "skills")
    # "!**" drops the skills folder too: each team skill is put back by its exact path
    skills = ["!**", *(f"+{d}" for d in sorted((mine / "skills").iterdir()))]
    lean = LEAN_PI | {"skills": skills} | ({"compaction": compaction} if compaction is not None else {})
    proxy.put(mine / "settings.json", json.dumps(lean, indent=2) + "\n")
    proxy.put(mine / "mcp.json", json.dumps({"mcpServers": {"linear": {"url": LINEAR}}}, indent=2) + "\n")
    link(mine / "mcp-auth.json", own / "mcp-auth.json")
    if not proxied:
        for name in ("auth.json", "models.json"):
            if (own / name).exists():
                link(mine / name, own / name)
        env.update(proxy.pi_dirs(own, mine))


# How each CLI a roster can start goes lean: each changes argv and env in place
ROUTES = {"claude": claude, "codex": codex, "agy": agy, "cursor-agent": grok, "pi": pi}


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit("usage: lean COMMAND...")
    cmd, env = list(argv), dict(os.environ)
    home, at = proxy.seat_home(), proxy.cli_at(cmd)
    if home is None or at is None:
        why = "TEAM_RUN or TEAM_SEAT is not set" if home is None else "no agent CLI in the command"
    else:
        try:  # a seat whose home cannot be made still starts, as it is
            why = ROUTES[Path(cmd[at]).name](cmd, at, env, home)
        except OSError as e:
            why = f"its home could not be made: {e}"
    print(f"lean: {'your own setup: ' + why if why else 'the team plugin and Linear alone'}", file=sys.stderr)
    if why:
        cmd, env = list(argv), dict(os.environ)
    os.execvpe(cmd[0], cmd, env)


if __name__ == "__main__":
    main(sys.argv[1:])
