#!/usr/bin/env python3
"""Start a seat's CLI through your own CLI API proxy, as a Rex lane's lane-proxy sends every agent:
  proxy.py COMMAND...   (bin/proxied, which a team run puts in front of each seat's command)

The repo's own .env (or the file AGENT_TEAM_PROXY_ENV names) holds LANE_PROXY (the proxy's address)
and LANE_PROXY_KEY (its one key), as a Rex lanes' .env holds them, read at every launch as ./lane
reads that one, whatever the launcher's shell was given. They are read here too, as the seat starts, so the key is
never typed into a tab. Each CLI is sent there for this process alone, never through your own CLI
settings. When the file names no proxy, or the proxy does not answer, the CLI starts on your own
login, and says which."""

import http.client
import json
import os
import sys
import urllib.request
from pathlib import Path

# Grok knows a model by its name and effort together, as grok-4.7-high
EFFORTS = ("low", "medium", "high", "xhigh")
# What a Claude seat drops when it goes through the proxy, as lane-proxy does: either would win over it
LOGINS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")


def pairs(path: Path) -> dict[str, str]:
    """Each NAME=value line of a .env file, its quotes stripped; none when it cannot be read as text."""
    try:
        text = path.read_text()
    except (OSError, ValueError):
        return {}
    found = {}
    for line in text.splitlines():
        name, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep:
            found[name] = value.strip().strip("'\"")
    return found


def settings(path: Path) -> dict[str, str] | None:
    """{"address", "key"} from the file, or None when either is missing."""
    found = pairs(path)
    if not found.get("LANE_PROXY") or not found.get("LANE_PROXY_KEY"):
        return None
    return {"address": found["LANE_PROXY"].rstrip("/"), "key": found["LANE_PROXY_KEY"]}


def ours() -> Path:
    """The repo's own .env, gitignored: the checkout these scripts are in, or, when Claude Code runs them
    from its plugin cache (<plugins>/cache/<marketplace>/<plugin>/<version>), the marketplace's checkout,
    which its known_marketplaces.json names."""
    here = Path(__file__).resolve().parents[3]
    if here.parent.name == "cache":
        try:
            known = json.loads((here.parent.parent / "known_marketplaces.json").read_text())
            return Path(known[here.name]["installLocation"]) / ".env"
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return here / ".env"


OURS = ours()


def setting(env) -> Path | None:
    """The file holding your proxy's address and key (the one AGENT_TEAM_PROXY_ENV names, else the
    repo's .env), or None when it holds none."""
    path = env_file(env)
    return path if settings(path) else None


def env_file(env) -> Path:
    """The file your settings are kept in: the one AGENT_TEAM_PROXY_ENV names, else the repo's .env."""
    named = env.get("AGENT_TEAM_PROXY_ENV")
    return Path(named).expanduser().absolute() if named else OURS  # named in seats that start elsewhere


def value(name: str, env=os.environ) -> str | None:
    """A setting: the environment's, else the settings file's, else the repo's .env (which a machine
    keeping its proxy in a file of its own still holds its other settings in)."""
    return env.get(name) or pairs(env_file(env)).get(name) or pairs(OURS).get(name) or None


def answers(proxy: dict[str, str], timeout: float = 5) -> bool:
    """Whether the proxy lists its models for this key."""
    try:  # an address written without http:// is refused here, as no URL
        request = urllib.request.Request(
            proxy["address"] + "/v1/models", headers={"Authorization": f"Bearer {proxy['key']}"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            listed = json.load(response)
            return response.status == 200 and isinstance(listed, dict) and bool(listed.get("data"))
    except (OSError, ValueError, http.client.HTTPException):
        return False


def option(argv: list[str], names: tuple[str, ...]) -> tuple[int, str] | None:
    """(index of its value, value) of the first of `names` in argv, as `--model X` or `--model=X`."""
    for i, word in enumerate(argv):
        if word in names and i + 1 < len(argv):
            return i + 1, argv[i + 1]
        for n in names:
            if n.startswith("--") and word.startswith(n + "="):
                return i, word.split("=", 1)[1]
    return None


def set_option(argv: list[str], at: int, value: str) -> None:
    argv[at] = f"{argv[at].split('=', 1)[0]}={value}" if argv[at].startswith("--") and "=" in argv[at] else value


def homes_of(run: Path) -> Path:
    """Where a run's seats keep their own homes: beside the run, never in it, as issue lanes with
    no store serve the whole run folder, and a seat's home holds its live transcripts."""
    return run.parent / ".homes" / run.name


def seat_home() -> Path | None:
    """The seat's own home, mirroring yours (.grok, .pi/agent): scratch, never saved as it is."""
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    return homes_of(Path(run)) / seat if run and seat else None


def put(path: Path, text: str, mode: int = 0o644) -> None:
    """`text` as the file at `path` in a seat home, replacing a link there, never writing through it:
    a seat started off the proxy holds links to your own files where the proxy writes its own."""
    new = path.with_name(path.name + ".new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "w") as f:
        f.write(text)
    new.replace(path)


def toml_str(s: str) -> str:
    # a JSON string is a TOML basic string, but for the \uD83D surrogate pairs JSON writes past U+FFFF
    # and a raw DEL, which TOML refuses
    return json.dumps(s, ensure_ascii=False).replace("\x7f", "\\u007f")


def grok_config(model: str, proxy: dict[str, str]) -> str:
    """The seat's whole Grok config: one model table for its model and effort, as lane-proxy writes it.
    Nothing of yours is copied: your config can hold keys (api_key, extra_headers), and the run folder
    can be served."""
    base, _, effort = model.rpartition("-")
    if effort not in EFFORTS or not base:
        base, effort = model, ""
    table = [f"[model.{toml_str(model)}]", f"model = {toml_str(base)}", f"base_url = {toml_str(proxy['address'] + '/v1')}",
             'env_key = "LANE_PROXY_KEY"', *([f"reasoning_effort = {toml_str(effort)}"] if effort else [])]  # fmt: skip
    return "\n".join(table) + "\n"


def own_json(path: Path) -> dict:
    """A JSON object of your own CLI settings, or {} when there is none."""
    try:
        got = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def claude(argv: list[str], at: int, env: dict[str, str], proxy: dict[str, str]) -> str | None:
    for name in LOGINS:
        env.pop(name, None)
    env |= {"ANTHROPIC_BASE_URL": proxy["address"], "ANTHROPIC_AUTH_TOKEN": proxy["key"]}
    return None


def codex(argv: list[str], at: int, env: dict[str, str], proxy: dict[str, str]) -> str | None:
    """A provider on the command line: Codex's own config.toml stays as it is."""
    provider = "model_providers.agent-team-proxy"
    argv[at + 1 : at + 1] = [
        "-c", 'model_provider="agent-team-proxy"',
        "-c", f'{provider}.name="agent-team-proxy"',
        "-c", f"{provider}.base_url={toml_str(proxy['address'] + '/v1')}",
        "-c", f'{provider}.env_key="LANE_PROXY_KEY"',
        "-c", f'{provider}.wire_api="responses"',
    ]  # fmt: skip
    env["LANE_PROXY_KEY"] = proxy["key"]
    return None


def agy(argv: list[str], at: int, env: dict[str, str], proxy: dict[str, str]) -> str | None:
    """It calls the proxy as the Gemini API, which knows a model by its gemini-api:// name."""
    found = option(argv, ("--model", "-m"))
    if found and not found[1].startswith("gemini-api://"):
        set_option(argv, found[0], "gemini-api://" + found[1])
    argv[at + 1 : at + 1] = ["--settings", '{"modelProvider": "gemini"}']
    env |= {"GOOGLE_GEMINI_BASE_URL": proxy["address"], "GEMINI_API_KEY": proxy["key"]}
    return None


def grok(argv: list[str], at: int, env: dict[str, str], proxy: dict[str, str]) -> str | None:
    """Grok reads its model tables from its home alone: the seat's own, holding this seat's table only."""
    home, found = seat_home(), option(argv, ("--model", "-m"))
    if home is None or found is None:
        return "TEAM_RUN or TEAM_SEAT is not set" if home is None else "its command names no --model"
    (home / ".grok").mkdir(parents=True, exist_ok=True)
    put(home / ".grok" / "config.toml", grok_config(found[1], proxy))
    env |= {"GROK_HOME": str(home / ".grok"), "LANE_PROXY_KEY": proxy["key"]}
    return None


def pi_dirs(own: Path, agent: Path) -> dict[str, str]:
    """pi's folders in the env, which every pi reads, where a pi before 1.8 has no --agent-dir: the
    seat's agent folder, and its sessions in yours (`own`), by the folder name pi gives the working
    directory, where the save and trace-to-skill look for them."""
    sessions = own / "sessions" / ("--" + os.getcwd().lstrip("/").replace("/", "-") + "--")
    return {"PI_CODING_AGENT_DIR": str(agent), "PI_CODING_AGENT_SESSION_DIR": str(sessions)}


def pi(argv: list[str], at: int, env: dict[str, str], proxy: dict[str, str]) -> str | None:
    """pi reads its providers from its agent folder alone: the seat's own, with your provider's models
    (bin/lean writes its settings); its sessions stay in yours."""
    home, found = seat_home(), option(argv, ("--model", "-m"))
    if home is None or found is None:
        return "TEAM_RUN or TEAM_SEAT is not set" if home is None else "its command names no --model"
    provider, sep, _ = found[1].partition("/")
    if not sep:
        return f"its model {found[1]!r} names no provider (provider/model)"
    own = Path(env.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent")
    agent = home / ".pi" / "agent"
    agent.mkdir(parents=True, exist_ok=True)
    # Only your provider's models and API go with it: its keys and headers stay out of the run, which a
    # file-run board serves whole, and pi reads "$NAME" from the env
    yours = own_json(own / "models.json").get("providers", {})
    yours = yours.get(provider) if isinstance(yours, dict) else None
    kept = {k: v for k, v in yours.items() if k in ("api", "models")} if isinstance(yours, dict) else {}
    if isinstance(kept.get("models"), list):  # a model's own baseUrl wins over the provider's: it goes too
        kept["models"] = [{k: v for k, v in m.items() if k not in ("baseUrl", "apiKey", "headers")}
                          if isinstance(m, dict) else m for m in kept["models"]]  # fmt: skip
    entry = {**kept, "baseUrl": proxy["address"] + "/v1", "apiKey": "$LANE_PROXY_KEY"}
    put(agent / "models.json", json.dumps({"providers": {provider: entry}}) + "\n")
    env["LANE_PROXY_KEY"] = proxy["key"]
    env.update(pi_dirs(own, agent))
    return None


# How each CLI a roster can start reaches the proxy: each changes argv and env in place, or says why not
ROUTES = {"claude": claude, "codex": codex, "agy": agy, "cursor-agent": grok, "pi": pi}
# The team's own wrappers carry a CLI's name (hooks/codex) and pass its words on: the CLI is past them
HOOKS = Path(__file__).resolve().parents[1] / "hooks"


def cli_at(argv: list[str]) -> int | None:
    """Where the agent CLI is in argv, past the team's wrappers (hooks/codex, bin/lean)."""
    return next((i for i, w in enumerate(argv) if Path(w).name in ROUTES and Path(w).resolve().parent != HOOKS), None)


def through(argv: list[str], env: dict[str, str], proxy: dict[str, str]) -> str | None:
    """Send the CLI in argv to the proxy, changing argv and env in place, or say why it cannot be."""
    at = cli_at(argv)
    if at is None:
        return "no agent CLI in the command"
    return ROUTES[Path(argv[at]).name](argv, at, env, proxy)


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit("usage: proxied COMMAND...")
    cmd, env = list(argv), dict(os.environ)
    found = setting(env)
    proxy = settings(found) if found else None
    if proxy is None:
        why = f"no LANE_PROXY and LANE_PROXY_KEY in {env.get('AGENT_TEAM_PROXY_ENV') or OURS}"
    elif not answers(proxy):
        why = "the proxy did not answer"
    else:
        try:  # a seat whose home cannot be made still starts, on your login
            why = through(cmd, env, proxy)
        except OSError as e:
            why = f"its home could not be made: {e}"
    print(f"proxied: {'your own login: ' + why if why else 'your CLI API proxy'}", file=sys.stderr)
    if why:
        cmd, env = list(argv), dict(os.environ)
    os.execvpe(cmd[0], cmd, env)


if __name__ == "__main__":
    main(sys.argv[1:])
