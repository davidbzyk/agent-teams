"""team.py over cmux (send, clear, status, the own-surface guard), discover and log, driven through
a fake `cmux` first on PATH."""

from __future__ import annotations

import json
import re
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import team as ht

# Records every call to calls.jsonl. read-screen serves screens/<surface>.txt (exit 1 for surfaces in
# `missing`); send exits 1 for surfaces in `drafts` (cmux refuses to type over a draft); send-key
# enter on a surface in `starts` makes its screen busy, on one in `opens` paints $FAKE_CMUX_MENU (and
# a forced one paints $FAKE_CMUX_AFTER, else an empty prompt) and on one in `refuses` fails unless
# forced, as cmux does into an open dialog; tree serves tree.json. agent message stores
# the message in messages.json and answers like cmux --json (state queued); the stored state is
# delivered for surfaces in `wakes`, failed for `fails`, else queued; it exits 1 for `muted`.
# agent inbox serves the stored messages for --surface, newest first.
FAKE_CMUX = r"""#!{python}
import json, os, sys
from pathlib import Path

state = Path(os.environ["FAKE_CMUX_STATE"])
argv = sys.argv[1:]
with (state / "calls.jsonl").open("a") as f:
    f.write(json.dumps(argv) + "\n")

def listed(name):
    p = state / name
    return p.read_text().split() if p.exists() else []

def surface():
    return argv[argv.index("--surface") + 1] if "--surface" in argv else ""

cmd = argv[0]
if cmd == "read-screen":
    if surface() in listed("missing"):
        sys.stderr.write("Error: not_found: No workspace or surface matches that target.\n")
        sys.exit(1)
    p = state / "screens" / (surface() + ".txt")
    sys.stdout.write(p.read_text() if p.exists() else "> \n")
elif cmd == "send":
    if surface() in listed("drafts"):
        sys.stderr.write("Error: the prompt holds a draft\n")
        sys.exit(1)
elif cmd == "send-key":
    screen, forced = state / "screens" / (surface() + ".txt"), "--force" in argv
    if surface() in listed("opens"):
        screen.write_text(os.environ.get("FAKE_CMUX_AFTER", "> \n") if forced else os.environ["FAKE_CMUX_MENU"])
    if surface() in listed("refuses") and not forced:
        sys.stderr.write("Error: waiting on a question or dialog\n")
        sys.exit(1)
    if surface() in listed("starts"):
        screen.write_text(os.environ["FAKE_CMUX_BUSY"])
elif cmd == "tree":
    sys.stdout.write((state / "tree.json").read_text())
elif cmd == "agent" and argv[1] == "message":
    target = argv[2]
    if target in listed("muted"):
        sys.stderr.write(f"Error: Recipient {target} has messages disabled.\n")
        sys.exit(1)
    store = state / "messages.json"
    msgs = json.loads(store.read_text()) if store.exists() else []
    st = "delivered" if target in listed("wakes") else "failed" if target in listed("fails") else "queued"
    m = {
        "id": f"{len(msgs) + 1:08d}-aaaa", "state": st, "body": argv[argv.index("--") + 1],
        "sender_name": argv[argv.index("--from") + 1], "recipient_surface_ref": target,
        "created_at": "2026-11-18T15:00:00Z",
        "failure_reason": "recipient_disabled" if st == "failed" else None,
    }
    store.write_text(json.dumps(msgs + [m]))
    print(json.dumps({**m, "state": "queued", "recipient_has_agent": False}))
elif cmd == "agent" and argv[1] == "inbox":
    store = state / "messages.json"
    msgs = json.loads(store.read_text()) if store.exists() else []
    print(json.dumps([m for m in msgs if m["recipient_surface_ref"] == surface()][::-1]))
else:
    sys.exit(3)
"""

IDLE = "earlier output\n\n> \n  ? for shortcuts\n"
BUSY = "working\n  ⏵⏵ bypass permissions on · esc to interrupt\n"
CODEX_BUSY = "output\n\n  gpt-6.2-sol high · Working · ~/x\n"
# What read-screen showed: Codex 0.174.0 after /new and Enter, and Antigravity after /clear was typed
# (its rows past the first are that Mac's own commands, so one stands in here).
CODEX_MENU = (
    "  Where should the new conversation run?\n"
    "› 1. Use current Git worktree  Keep using the current working directory\n"
    "  2. Create new Git worktree   Create a separate checkout of this repository in another directory\n"
    "  enter select · esc back\n"
)
CODEX_ROW_2 = CODEX_MENU.replace("› 1.", "  1.").replace("  2. Create", "› 2. Create")
CODEX_QUOTED = CODEX_MENU + "\n› \n  gpt-6.2-sol high · ~/x\n"
AGY_MENU = (
    "───────────────\n"
    "> /clear\n"
    "───────────────\n"
    "> /clear            Clear conversation and start a new one\n"
    "  /other            Another command\n"
    "   ↓ 27 more\n"
    "  ↑/↓ Navigate · enter Select · tab Complete\n"
    "esc to cancel                                  auto · model\n"
)
AGY_ROW_2 = AGY_MENU.replace(
    "> /clear            Clear", "  /clear            Clear"
).replace("  /other ", "> /other ")
AGY_DRAFT = AGY_MENU.replace("> /clear\n", "> notes /clear\n")
ROSTER = {
    "run": "mac-1",
    "transport": "cmux",
    "agents": {
        "orchestrator": {
            "tab_title": "orchestrator",
            "role": "orchestrator",
            "surface": "surface:1",
            "command": "claude",
        },
        "opus1": {
            "tab_title": "opus1",
            "surface": "surface:2",
            "model": "opus",
            "command": "claude",
        },
        "codex1": {
            "tab_title": "codex1",
            "surface": "surface:3",
            "model": "codex",
            "command": "codex",
        },
    },
}


def tree(caller="surface:1", titles=None):
    titles = titles or {
        "surface:1": "~/Projects/repo",
        "surface:2": "opus1",
        "surface:3": "sonnet1",
        "surface:4": "haiku2",
        "surface:5": "codex1",
        "surface:6": "sam@mac:~/Projects/repo",
        "surface:7": "foo1",
    }
    surfaces = [
        {"ref": ref, "title": t, "type": "terminal", "tty": f"ttys{i:03}"}
        for i, (ref, t) in enumerate(titles.items())
    ]
    surfaces.append({"ref": "surface:9", "title": "opus9", "type": "browser"})
    return {
        "caller": {"surface_ref": caller, "workspace_ref": "workspace:1"},
        "windows": [
            {
                "workspaces": [
                    {
                        "ref": "workspace:1",
                        "title": "Fixing reads",
                        "id": "W1",
                        "panes": [{"surfaces": surfaces}],
                    },
                    {
                        "ref": "workspace:2",
                        "title": "other",
                        "id": "W2",
                        "panes": [{"surfaces": []}],
                    },
                ]
            }
        ],
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = tmp_path / "cmux-state"
    (state / "screens").mkdir(parents=True)
    (state / "tree.json").write_text(json.dumps(tree()))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "cmux"
    fake.write_text(FAKE_CMUX.replace("{python}", sys.executable))
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:{__import__('os').environ['PATH']}")
    monkeypatch.setenv("FAKE_CMUX_STATE", str(state))
    monkeypatch.setenv("FAKE_CMUX_BUSY", BUSY)
    for var in (
        "TEAM_CMUX",
        "TEAM_RUN",
        "TEAM_FROM",
        "TEAM_SEAT",
        "TEAM_PAUSE",
        "TEAM_VERIFY_WAIT",
        "CMUX_TUI_SOCKET",
        "CMUX_TUI_TERMINAL_ID",
    ):
        monkeypatch.delenv(var, raising=False)
    run = tmp_path / "run"
    run.mkdir()
    (run / "agents.json").write_text(json.dumps(ROSTER))
    return type("Env", (), {"state": state, "run": run, "tmp": tmp_path})


def calls(env):
    f = env.state / "calls.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def sent(env):
    """The calls that put something into a surface (send, send-key, agent message)."""
    return [
        c
        for c in calls(env)
        if c[0] in ("send", "send-key") or c[:2] == ["agent", "message"]
    ]


def screen(env, surface, text):
    (env.state / "screens" / f"{surface}.txt").write_text(text)


def listed(env, name, *surfaces):
    (env.state / name).write_text(" ".join(surfaces))


def team(env, *argv, sleep=None):
    return ht.main(["--run", str(env.run), *argv], sleep=sleep or (lambda s: None))


# ------------------------------------------------------------------------------------------ send


def message_call(surface, text, sender="orchestrator"):
    return ["agent", "message", surface, "--from", sender, "--json", "--", text]


def test_idle_claude_seat_gets_a_cmux_message_and_nothing_is_typed(env, capsys):
    screen(env, "surface:2", IDLE)
    listed(env, "wakes", "surface:2")
    waits = []
    assert team(env, "send", "opus1", "read the brief", sleep=waits.append) == 0
    assert (
        capsys.readouterr().out.strip()
        == "sent to opus1 (cmux message 00000001, delivered)"
    )
    assert sent(env) == [
        message_call("surface:2", "[from orchestrator] read the brief")
    ]
    assert waits == [3.0]  # one wait, then the message's state is read from the inbox
    assert calls(env)[-1][:2] == ["agent", "inbox"]
    log = json.loads((env.run / "messages.jsonl").read_text())
    assert log["to"] == "opus1" and log["how"] == "cmux message 00000001, delivered"


def test_a_message_an_idle_seat_has_not_taken_exits_3(env, capsys):
    screen(env, "surface:2", IDLE)
    assert team(env, "send", "opus1", "go") == 3
    out = capsys.readouterr().out
    assert "still queued" in out and "wrapper" in out and "peek opus1" in out


def test_busy_claude_seat_gets_the_message_for_its_next_step(env, capsys):
    screen(env, "surface:2", BUSY)
    assert team(env, "send", "opus1", "approved") == 0
    assert "queued, not delivered: it takes it at its next step" in capsys.readouterr().out
    (call,) = sent(env)
    assert call == message_call("surface:2", "[from orchestrator] approved")
    assert "-" not in call and "--reply-to" not in call


def test_a_failed_or_refused_message_exits_1(env, capsys):
    screen(env, "surface:2", IDLE)
    listed(env, "fails", "surface:2")
    assert team(env, "send", "opus1", "hi") == 1
    assert "failed: recipient_disabled" in capsys.readouterr().err
    listed(env, "muted", "surface:2")
    assert team(env, "send", "opus1", "hi") == 1
    assert "messages disabled" in capsys.readouterr().err


def test_busy_codex_seat_gets_a_message_and_an_idle_one_is_typed(
    env, capsys, monkeypatch
):
    screen(env, "surface:3", CODEX_BUSY)
    assert team(env, "send", "codex1", "hi") == 0
    assert sent(env) == [message_call("surface:3", "[from orchestrator] hi")]
    # idle: codex hooks cannot wake it, so the line is pasted, then Enter, then the screen checked
    screen(env, "surface:3", IDLE)
    listed(env, "starts", "surface:3")
    monkeypatch.setenv("FAKE_CMUX_BUSY", CODEX_BUSY)
    capsys.readouterr()
    assert team(env, "send", "codex1", "go") == 0
    assert capsys.readouterr().out.strip() == "sent to codex1 (typed, started)"
    assert sent(env)[1:] == [
        ["send", "--surface", "surface:3", "--paste", "--", "[from orchestrator] go"],
        ["send-key", "--surface", "surface:3", "enter"],
    ]


def test_an_idle_codex_that_stays_idle_exits_3_and_one_with_a_draft_1(env, capsys):
    screen(env, "surface:3", IDLE)
    assert team(env, "send", "codex1", "go") == 3
    assert "still looks idle" in capsys.readouterr().out
    listed(env, "drafts", "surface:3")
    assert team(env, "send", "codex1", "go") == 1
    assert "would not type into its prompt" in capsys.readouterr().err
    assert [c[0] for c in sent(env)] == [
        "send",
        "send-key",
        "send",
    ]  # no Enter after the refusal


def test_long_message_goes_to_a_file_and_the_pointer_is_sent(env, capsys):
    screen(env, "surface:2", IDLE)
    listed(env, "wakes", "surface:2")
    assert team(env, "send", "opus1", "line one\nline two") == 0
    (msg,) = (env.run / "msgs").iterdir()
    assert msg.read_text() == "line one\nline two\n"
    assert (
        sent(env)[0][-1]
        == f"[from orchestrator] Message in {msg.resolve()}; read it in full."
    )


def test_inbox_counts_per_seat_and_lists_one_seats_messages(env, capsys):
    screen(env, "surface:2", IDLE)
    listed(env, "wakes", "surface:2")
    assert team(env, "send", "opus1", "first") == 0
    assert team(env, "send", "opus1", "second") == 0
    capsys.readouterr()
    assert team(env, "inbox") == 0
    rows = {
        ln.split()[0]: ln.split()[1:] for ln in capsys.readouterr().out.splitlines()[1:]
    }
    assert rows["opus1"] == ["0", "2", "0", "0"] and rows["codex1"] == [
        "0",
        "0",
        "0",
        "0",
    ]
    assert team(env, "inbox", "opus1") == 0
    out = capsys.readouterr().out.splitlines()
    assert "00000002" in out[1] and "[from orchestrator] second" in out[1]


def test_missing_surface_is_refused(env, capsys):
    listed(env, "missing", "surface:2")
    assert team(env, "send", "opus1", "hi") == 1
    assert "missing" in capsys.readouterr().err
    assert sent(env) == []


# ----------------------------------------------------------------------------- own-surface guard


def test_send_and_clear_never_go_into_the_callers_own_surface(env, capsys):
    (env.state / "tree.json").write_text(json.dumps(tree(caller="surface:2")))
    screen(env, "surface:2", IDLE)
    assert team(env, "send", "opus1", "hi") == 1
    assert team(env, "clear", "opus1") == 1
    assert capsys.readouterr().err.count("your own surface") == 2
    assert sent(env) == []


def test_a_detached_command_wakes_the_seat_that_started_it(env, capsys):
    (env.state / "tree.json").write_text(json.dumps(tree(caller="surface:2")))  # the seat's own tab
    screen(env, "surface:2", IDLE)
    listed(env, "wakes", "surface:2")
    assert team(env, "send", "opus1", "tests: exit 0", "--from", "command") == 0
    assert "your own surface" not in capsys.readouterr().err
    assert sent(env) == [message_call("surface:2", "[from command] tests: exit 0", "command")]


@pytest.mark.parametrize("script", ["minder", "checker"])
def test_the_runs_own_scripts_reach_the_seat_they_were_started_from(env, script):
    (env.state / "tree.json").write_text(json.dumps(tree(caller="surface:2")))
    screen(env, "surface:2", BUSY)
    assert team(env, "send", "opus1", "a mistake", "--from", script) == 0
    assert any("surface:2" in call and f"[from {script}] a mistake" in call for call in map(str, sent(env)))


def test_outside_cmux_the_guard_lets_the_send_through(env, capsys):
    (env.state / "tree.json").write_text("not json")
    screen(env, "surface:2", IDLE)
    listed(env, "wakes", "surface:2")
    assert team(env, "send", "opus1", "hi") == 0


# ----------------------------------------------------------------------------------------- clear


def test_clear_types_the_slash_command_unpasted_then_enter(env, capsys):
    screen(env, "surface:3", IDLE)
    assert team(env, "clear", "codex1") == 0
    assert sent(env) == [
        ["send", "--surface", "surface:3", "--", "/new"],
        ["send-key", "--surface", "surface:3", "enter"],
    ]
    assert capsys.readouterr().out.strip() == "cleared codex1 (/new)"


def agy_seat(env):
    """An Antigravity seat, agy1, on surface:4."""
    seat = {
        "tab_title": "agy1",
        "surface": "surface:4",
        "model": "agy",
        "command": "agy",
    }
    roster = {**ROSTER, "agents": {**ROSTER["agents"], "agy1": seat}}
    (env.run / "agents.json").write_text(json.dumps(roster))


def opens_menu(env, monkeypatch, surface, menu, refused=False):
    """The seat's Enter opens `menu`; cmux refuses that Enter when `refused`; a forced Enter closes it."""
    monkeypatch.setenv("FAKE_CMUX_MENU", menu)
    listed(env, "opens", surface)
    if refused:
        listed(env, "refuses", surface)


def forced(env):
    """The Enters that went in with --force."""
    return [c for c in sent(env) if "--force" in c]


def test_clear_presses_enter_on_the_menu_codex_opens(env, capsys, monkeypatch):
    opens_menu(env, monkeypatch, "surface:3", CODEX_MENU)
    assert team(env, "clear", "codex1") == 0
    assert sent(env) == [
        ["send", "--surface", "surface:3", "--", "/new"],
        ["send-key", "--surface", "surface:3", "enter"],
        ["send-key", "--force", "--surface", "surface:3", "enter"],
    ]
    assert capsys.readouterr().out.strip() == "cleared codex1 (/new)"


def test_clear_forces_the_enter_cmux_refused_at_agys_command_list(
    env, capsys, monkeypatch
):
    agy_seat(env)
    opens_menu(env, monkeypatch, "surface:4", AGY_MENU, refused=True)
    assert team(env, "clear", "agy1") == 0
    assert forced(env) == [["send-key", "--force", "--surface", "surface:4", "enter"]]
    assert capsys.readouterr().out.strip() == "cleared agy1 (/clear)"


@pytest.mark.parametrize(
    "seat,surface,menu,refused",
    [
        ("codex1", "surface:3", CODEX_ROW_2, False),
        ("codex1", "surface:3", CODEX_QUOTED, False),
        ("codex1", "surface:3", CODEX_MENU + CODEX_ROW_2, False),
        ("agy1", "surface:4", AGY_ROW_2, True),
        ("agy1", "surface:4", AGY_DRAFT, True),
        ("agy1", "surface:4", AGY_MENU + AGY_ROW_2, True),
    ],
)
def test_clear_forces_enter_only_on_the_wanted_row_at_the_end_of_the_screen(
    env, capsys, monkeypatch, seat, surface, menu, refused
):
    agy_seat(env)
    opens_menu(env, monkeypatch, surface, menu, refused)
    assert team(env, "clear", seat) == 1
    assert "did not finish" in capsys.readouterr().err
    assert forced(env) == []


def test_clear_says_so_when_the_menu_is_still_up_after_its_one_forced_enter(
    env, capsys, monkeypatch
):
    opens_menu(env, monkeypatch, "surface:3", CODEX_MENU)
    monkeypatch.setenv("FAKE_CMUX_AFTER", CODEX_MENU)
    assert team(env, "clear", "codex1") == 1
    assert "did not finish" in capsys.readouterr().err
    assert len(forced(env)) == 1


def test_a_refused_enter_with_no_menu_on_screen_fails_as_it_always_did(env, capsys):
    agy_seat(env)
    listed(env, "refuses", "surface:4")
    assert team(env, "clear", "agy1") == 2
    assert "cmux send-key enter failed" in capsys.readouterr().err
    assert forced(env) == []


RULE = "─" * 40
AGY_STATUS = "esc to cancel                    auto · model"
AGY_EMPTY = f"└ Tip: You can switch conversations with /resume.\n{RULE}\n>\n{RULE}\n{AGY_STATUS}\n"


@pytest.mark.parametrize(
    "shown",
    [
        AGY_EMPTY,
        f"out\n{RULE}\n>\n{RULE}\n  ● [20:03:52] a task running\n{RULE}\n{AGY_STATUS}\n",
        # a fresh seat: the empty prompt shows its mode's hint (captured live)
        f"out\n{RULE}\n> Auto mode: edits & safe commands auto-approved (shift+tab to cycle)\n{RULE}\n{AGY_STATUS}\n",
    ],
)
def test_a_line_goes_to_agys_empty_prompt_that_cmux_takes_for_a_dialog(env, capsys, shown):
    agy_seat(env)
    screen(env, "surface:4", shown)
    listed(env, "refuses", "surface:4")
    team(env, "send", "agy1", "hello")
    assert sent(env) == [
        ["send", "--surface", "surface:4", "--force", "--paste", "--", "[from orchestrator] hello"],
        ["send-key", "--force", "--surface", "surface:4", "enter"],
    ]


@pytest.mark.parametrize(
    "shown",
    [
        AGY_MENU,
        f"out\n{RULE}\n> a draft\n{RULE}\n{AGY_STATUS}\n",
        f"⣾  Reading file...\n{RULE}\n> a draft\n{RULE}\n{AGY_STATUS}\n",  # busy, with a draft
    ],
)
def test_a_line_is_never_forced_over_agys_draft_or_menu(env, capsys, shown):
    agy_seat(env)
    screen(env, "surface:4", shown)
    listed(env, "drafts", "surface:4")
    assert team(env, "send", "agy1", "hello") == 1
    assert forced(env) == []


def test_a_busy_agy_seat_gets_the_line_forced_into_its_own_queue(env, capsys):
    agy_seat(env)
    screen(env, "surface:4", "⣾  Reading file...\n" + AGY_EMPTY.split("\n", 1)[1])
    listed(env, "refuses", "surface:4")  # cmux takes agy's turn for an open dialog
    assert team(env, "send", "agy1", "hello") == 0
    assert "queued" in capsys.readouterr().out
    assert sent(env) == [
        ["send", "--surface", "surface:4", "--force", "--paste", "--", "[from orchestrator] hello"],
        ["send-key", "--force", "--surface", "surface:4", "enter"],
    ]


# ---------------------------------------------------------------------------------- send --log


def test_send_log_sends_and_logs_under_the_senders_name(env, capsys):
    (env.run / "logbook.md").write_text("")
    listed(env, "wakes", "surface:1")
    long = "and the diff " * 40
    argv = ("send", "orchestrator", f"plan ready\nT1 {long}", "--from", "opus1", "--log", "plan sent")
    (env.state / "tree.json").write_text(json.dumps(tree(caller="surface:2")))
    assert team(env, *argv, "--pr", "7") == 0
    assert (env.run / "logbook.md").read_text().endswith(
        f"| opus1 · PR 7 | plan sent | plan ready T1 {long.strip()} |\n"
    )


@pytest.mark.parametrize(
    "event,why",
    [("plan sent", "refused"), ("done; rm", "bad event"), ("done", "no logbook"), ("done", "read only")],
)
def test_send_log_does_both_or_neither(env, capsys, event, why):
    if why != "no logbook":
        (env.run / "logbook.md").write_text("")
    if why == "read only":
        (env.run / "logbook.md").chmod(0o444)
    if why == "refused":
        listed(env, "muted", "surface:2")
    assert team(env, "send", "opus1", "hi", "--log", event) != 0
    if why == "refused":
        assert (env.run / "logbook.md").read_text() == ""
    else:
        assert sent(env) == []


# -------------------------------------------------------------------------------------- assign


@pytest.fixture
def ticket(env, monkeypatch):
    """T1, open, on the run's board."""
    monkeypatch.setenv("BOARD_LIVE", "0")
    import board

    title = "fix the page so the loader keeps every row of the sheet it reads, past the eightieth character"
    assert board.main(["--run", str(env.run), "--seat", "orchestrator", "add", title, "--class", "build",
                       "--repo", "acme/app", "--base", "dev"]) == 0  # fmt: skip
    return lambda *argv: board.main(["--run", str(env.run), *argv])


def test_assign_clears_the_seat_and_sends_one_message_with_all_it_needs(env, capsys, ticket):
    listed(env, "wakes", "surface:2")
    capsys.readouterr()
    assert team(env, "assign", "opus1", "T1") == 0
    assert capsys.readouterr().out.startswith("T1: build class, rung any; opus1 is on no listed rung\n")
    typed, enter, message = sent(env)
    assert typed == ["send", "--surface", "surface:2", "--", "/clear"]
    text = assigned(message[-1])
    for part in ("past the eightieth character (class build, repo acme/app, base dev)", "orchestrator is asking",
                 str(env.run.resolve() / "brief.md"), "In a team run, these win", "`board take T1`",
                 "builder/review-findings"):  # fmt: skip
        assert part in text


def test_assign_names_the_group_references_and_refuses_a_ticket_with_no_class(env, capsys, ticket):
    (env.run / "lineup.json").write_text(json.dumps({"lineup": "server-b"}))
    listed(env, "wakes", "surface:2")
    assert team(env, "assign", "opus1", "T1") == 0
    text = assigned(sent(env)[-1][-1])
    assert "server-b/references/lane-handbook.md" in text and "server-b/references/no-subagents.md" in text
    ticket("--seat", "orchestrator", "add", "no class yet")
    capsys.readouterr()
    assert team(env, "assign", "opus1", "T2") == 1
    assert "T2 has no class" in capsys.readouterr().err


def assigned(line: str) -> str:
    """The assignment a sent line carries, read from its file when it went as one."""
    m = re.search(r"Message in (\S+); read it in full", line)
    return Path(m.group(1)).read_text() if m else line


def test_assign_sends_nothing_when_the_seat_may_not_take_it_or_is_busy(env, capsys, ticket):
    ticket("--seat", "codex1", "take", "T1")
    assert team(env, "assign", "opus1", "T1") == 1
    assert "T1 is taken by codex1" in capsys.readouterr().err
    assert team(env, "assign", "opus1", "T9") != 0
    ticket("--seat", "codex1", "drop", "T1", "stuck")
    screen(env, "surface:2", BUSY)
    assert team(env, "assign", "opus1", "T1") == 1
    assert sent(env) == []


def test_a_claude_seat_is_not_read_after_its_clear(env, capsys):
    assert team(env, "clear", "opus1") == 0
    assert [c[0] for c in calls(env)][-2:] == ["send", "send-key"]


def relay_roster(env):
    """The roster of seats orchestra started on another Mac with cmux ssh."""
    (env.run / "agents.json").write_text(json.dumps({**ROSTER, "ssh": "studio"}))


def test_from_this_mac_a_seat_on_another_mac_gets_the_line_typed(env, capsys):
    # that Mac's cmux-tui hosts the seat and runs its Claude hooks, so no agent message
    relay_roster(env)
    screen(env, "surface:2", IDLE)
    listed(env, "starts", "surface:2")
    assert team(env, "send", "opus1", "hello") == 0
    assert sent(env) == [
        [
            "send",
            "--surface",
            "surface:2",
            "--paste",
            "--",
            "[from orchestrator] hello",
        ],
        ["send-key", "--surface", "surface:2", "enter"],
    ]


FAKE_TUI = r"""#!{python}
import json, os, sys
from pathlib import Path

state = Path(os.environ["FAKE_CMUX_STATE"])
argv = sys.argv[1:]
with (state / "tui-calls.jsonl").open("a") as f:
    f.write(json.dumps(argv) + "\n")
if argv[:1] == ["--session"]:
    argv = argv[2:]
if argv == ["--json", "tab", "list"]:
    print(json.dumps([
        {"name": "orchestrator", "content_kind": "terminal", "content_id": "term_o"},
        {"name": "opus1", "content_kind": "terminal", "content_id": "term_1"},
        {"name": "web", "content_kind": "browser", "content_id": "web_1"},
    ]))
elif argv[:1] == ["terminal"] and argv[2:] == ["screen", "read"]:
    p = state / "screens" / (argv[1] + ".txt")
    sys.stdout.write(p.read_text() if p.exists() else "> \n")
elif argv[:1] == ["terminal"] and argv[2] in ("write", "keys"):
    pass
else:
    sys.exit(3)
"""


def tui(env, monkeypatch):
    """Inside a tab of a cmux ssh workspace on the seats' Mac: cmux-tui, and no cmux CLI."""
    relay_roster(env)
    fake = env.tmp / "bin" / "cmux-tui"
    fake.write_text(FAKE_TUI.replace("{python}", sys.executable))
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("CMUX_TUI_SOCKET", str(env.tmp / "tui.sock"))
    screen(env, "term_1", IDLE)


def tui_calls(env):
    f = env.state / "tui-calls.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def test_on_the_seats_mac_cmux_tui_writes_the_line_into_the_seats_terminal(
    env, capsys, monkeypatch
):
    tui(env, monkeypatch)
    assert team(env, "send", "opus1", "hello") == 0
    assert tui_calls(env)[-2:] == [
        ["terminal", "term_1", "write", "--text", "[from orchestrator] hello"],
        ["terminal", "term_1", "keys", "enter"],
    ]  # the seat is found by its tab name
    assert calls(env) == []  # no cmux CLI there


def test_a_cmux_tui_roster_reaches_its_named_session_from_any_shell(
    env, capsys, monkeypatch
):
    # lanes_up.py's roster: no cmux surfaces, each seat a tab of one cmux-tui session
    tui(env, monkeypatch)
    monkeypatch.delenv("CMUX_TUI_SOCKET")
    roster = {
        "transport": "cmux-tui",
        "tui_session": "lanes",
        "agents": {"opus1": {"tab_title": "opus1", "command": "claude --model opus"}},
    }
    (env.run / "agents.json").write_text(json.dumps(roster))
    assert team(env, "send", "opus1", "hello") == 0
    assert tui_calls(env)[-1] == [
        "--session",
        "lanes",
        "terminal",
        "term_1",
        "keys",
        "enter",
    ]


def test_a_pi_seat_is_busy_while_working_shows_and_clears_with_new(
    env, capsys, monkeypatch
):
    tui(env, monkeypatch)
    roster = {
        "transport": "cmux-tui",
        "tui_session": "lanes",
        "agents": {
            "opus1": {"tab_title": "opus1", "command": "pi --model deepseek-v4-pro"}
        },
    }
    (env.run / "agents.json").write_text(json.dumps(roster))
    # pi 1.5, captured on a Mac
    screen(env, "term_1", "a river\n── ⠧ Working ──────\n──────\n/private/tmp\n")
    assert team(env, "clear", "opus1") == 1
    screen(env, "term_1", IDLE)
    assert team(env, "clear", "opus1") == 0
    assert tui_calls(env)[-2] == [
        "--session",
        "lanes",
        "terminal",
        "term_1",
        "write",
        "--text",
        "/new",
    ]


def test_a_codex_seat_over_cmux_tui_gets_its_second_enter_on_the_menu(
    env, capsys, monkeypatch
):
    tui(env, monkeypatch)
    roster = {
        "transport": "cmux-tui",
        "tui_session": "lanes",
        "agents": {"opus1": {"tab_title": "opus1", "command": "codex"}},
    }
    (env.run / "agents.json").write_text(json.dumps(roster))
    screen(env, "term_1", CODEX_MENU)  # the fake's screen does not change on Enter
    assert team(env, "clear", "opus1") == 1
    assert "did not finish" in capsys.readouterr().err
    enter = ["--session", "lanes", "terminal", "term_1", "keys", "enter"]
    assert tui_calls(env).count(enter) == 2


def test_on_the_seats_mac_a_seat_never_types_into_its_own_terminal(
    env, capsys, monkeypatch
):
    tui(env, monkeypatch)
    monkeypatch.setenv("CMUX_TUI_TERMINAL_ID", "term_1")
    assert team(env, "clear", "opus1") == 1
    assert "your own terminal" in capsys.readouterr().err
    assert not [c for c in tui_calls(env) if c[2:3] == ["write"]]


def test_a_team_wake_message_reaches_the_tab_that_started_the_watch(env, capsys, monkeypatch):
    import wake

    tui(env, monkeypatch)
    monkeypatch.setenv("CMUX_TUI_TERMINAL_ID", "term_1")  # the watch keeps the environment of opus1's tab
    team(env, "send", "opus1", "Deploy run 42 has ended: success.", "--from", wake.SENDER)
    assert "your own terminal" not in capsys.readouterr().err
    assert [c for c in tui_calls(env) if c[2:3] == ["write"]]


def test_clear_refuses_a_busy_seat_and_a_drafted_prompt(env, capsys):
    screen(env, "surface:2", BUSY)
    assert team(env, "clear", "opus1") == 1
    screen(env, "surface:2", IDLE)
    listed(env, "drafts", "surface:2")
    assert team(env, "clear", "opus1") == 1
    assert "would not type /clear" in capsys.readouterr().err
    assert [c[0] for c in sent(env)] == [
        "send"
    ]  # the refused send, and no Enter after it


# ---------------------------------------------------------------------------------------- status


def test_status_reads_each_surface(env, capsys):
    screen(env, "surface:1", IDLE)
    screen(env, "surface:2", BUSY)
    listed(env, "missing", "surface:3")
    assert team(env, "status") == 1
    rows = dict(ln.split() for ln in capsys.readouterr().out.splitlines()[1:])
    assert rows == {"orchestrator": "idle", "opus1": "busy", "codex1": "missing"}


def test_roster_shows_surfaces_and_a_bad_transport_exits_2(env, capsys):
    assert team(env, "roster", "--json") == 0
    rows = json.loads(capsys.readouterr().out)
    assert {r["tab"]: r["target"] for r in rows}["opus1"] == "surface:2"
    (env.run / "agents.json").write_text(json.dumps({**ROSTER, "transport": "zellij"}))
    assert team(env, "status") == 2
    no_surface = {
        **ROSTER,
        "agents": {"x1": {"tab_title": "x1", "tmux_target": "%1", "command": "claude"}},
    }
    (env.run / "agents.json").write_text(json.dumps(no_surface))
    assert team(env, "roster") == 2
    assert "needs tab_title and surface" in capsys.readouterr().err


# -------------------------------------------------------------------------------------- discover


def test_discover_builds_a_cmux_roster_from_the_workspace(env, capsys):
    out = env.tmp / "team" / "agents.json"
    assert (
        ht.main(
            [
                "discover",
                "--workspace",
                "Fixing reads",
                "--name",
                "mac-1",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    printed = capsys.readouterr()
    assert "4 seats, orchestrator surface:1" in printed.out
    assert "skipped foo1" in printed.err
    data = json.loads(out.read_text())
    assert (
        data["transport"] == "cmux"
        and data["run"] == "mac-1"
        and data["workspace"] == "workspace:1"
    )
    assert {
        k: (v["surface"], v["command"], v["model"]) for k, v in data["agents"].items()
    } == {
        "orchestrator": ("surface:1", "claude", ""),
        "opus1": ("surface:2", "claude", "opus"),
        "sonnet1": ("surface:3", "claude", "sonnet"),
        "haiku2": ("surface:4", "claude", "haiku"),
        "codex1": ("surface:5", "codex", "codex"),
    }
    # the roster works with the other commands
    (env.run / "agents.json").write_text(out.read_text())
    assert team(env, "roster") == 0


def test_discover_orchestrator_option_and_workspace_by_ref(env, capsys):
    (env.state / "tree.json").write_text(json.dumps(tree(caller=None)))
    assert ht.main(["discover", "--workspace", "workspace:1", "--name", "r"]) == 2
    assert "no orchestrator" in capsys.readouterr().err
    assert (
        ht.main(
            [
                "discover",
                "--workspace",
                "W1",
                "--name",
                "r",
                "--orchestrator",
                "surface:2",
            ]
        )
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert (
        data["agents"]["orchestrator"]["surface"] == "surface:2"
        and "opus1" not in data["agents"]
    )


def test_discover_refuses_an_unknown_workspace_a_seatless_one_and_duplicate_titles(
    env, capsys
):
    assert ht.main(["discover", "--workspace", "nope", "--name", "r"]) == 2
    assert ht.main(["discover", "--workspace", "other", "--name", "r"]) == 2
    dup = tree(titles={"surface:1": "x", "surface:2": "opus1", "surface:3": "opus1"})
    (env.state / "tree.json").write_text(json.dumps(dup))
    assert ht.main(["discover", "--workspace", "workspace:1", "--name", "r"]) == 2
    err = capsys.readouterr().err
    assert "matched 0" in err and "no seat surfaces" in err and "two surfaces" in err


# ------------------------------------------------------------------------------------------- log


def test_log_appends_one_row_and_keeps_the_table_intact(env, capsys):
    (env.run / "logbook.md").write_text(
        "| Time | Seat · PR | Event | Detail |\n|---|---|---|---|\n"
    )
    assert (
        team(env, "log", "opus1", "PR open", "https://x/pull/7 | ready", "--pr", "07")
        == 0
    )
    assert team(env, "log", "orchestrator", "merged", "07 at abc123") == 0
    rows = (env.run / "logbook.md").read_text().splitlines()[2:]
    assert len(rows) == 2
    assert rows[0].endswith("| opus1 · PR 07 | PR open | https://x/pull/7 / ready |")
    assert rows[1].endswith("| orchestrator | merged | 07 at abc123 |")
    assert all(r.count("|") == 5 for r in rows)


def test_log_refuses_bad_fields_and_a_missing_logbook(env, capsys):
    assert team(env, "log", "opus1", "done", "x") == 2  # no logbook yet
    (env.run / "logbook.md").write_text("")
    assert team(env, "log", "opus1", "done", "two\nlines") == 2
    assert team(env, "log", "opus1", "done; rm -rf", "x") == 2
    assert team(env, "log", "opus1", "done", "bell\x07") == 2
    assert team(env, "log", "opus1", "done", "  ") == 2
    assert team(env, "log", "opus1", "done", "x", "--pr", "12\n| a | b | c | d |") == 2
    assert (env.run / "logbook.md").read_text() == ""


# ------------------------------------------------------------------------------ the cmux command


def old_cmux_first_on_path(env, monkeypatch):
    """An older cmux install ahead of the fake on PATH, which answers every command with an error."""
    old = env.tmp / "old"
    old.mkdir()
    (old / "cmux").write_text("#!/bin/sh\necho 'unknown resource scope' >&2\nexit 1\n")
    (old / "cmux").chmod(0o755)
    monkeypatch.setenv("PATH", f"{old}:{__import__('os').environ['PATH']}")


def test_the_cmux_command_is_the_override_then_the_apps_own_binary_then_path(monkeypatch):
    monkeypatch.delenv("TEAM_CMUX", raising=False)
    assert ht.cmux_base("TEAM_CMUX") == ["cmux"]
    monkeypatch.setenv("CMUX_BUNDLED_CLI_PATH", "/Applications/My Apps/cmux.app/bin/cmux")
    assert ht.cmux_base("TEAM_CMUX") == ["/Applications/My Apps/cmux.app/bin/cmux"]
    monkeypatch.setenv("TEAM_CMUX", "other --flag")
    assert ht.cmux_base("TEAM_CMUX") == ["other", "--flag"]


def test_a_seat_reaches_the_apps_cmux_when_an_older_one_comes_first_on_path(env, monkeypatch):
    old_cmux_first_on_path(env, monkeypatch)
    assert ht.Cmux().run("tree", "--json").returncode != 0  # the failure a seat saw
    monkeypatch.setenv("CMUX_BUNDLED_CLI_PATH", str(env.tmp / "bin" / "cmux"))
    assert ht.Cmux().run("tree", "--json").returncode == 0
