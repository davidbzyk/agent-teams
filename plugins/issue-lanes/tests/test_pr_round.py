from __future__ import annotations

import json

import pr_round
import pytest
from conftest import make_thread


def run(capsys, *argv):
    rc = pr_round.main(list(argv))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def two_pages(gh_env):
    page1 = [
        make_thread("PRRT_1"),
        make_thread("PRRT_2", resolved=True, path="src/b.py", line=None),
    ]
    page2 = [
        make_thread(
            "PRRT_3",
            outdated=True,
            line=None,
            comments=[("bob", "first"), ("alice", "ack"), ("bob", "last word")],
        )
    ]
    gh_env.configure(thread_pages=[page1, page2], pr_view={})


# ---- threads ---------------------------------------------------------------


def test_threads_joins_pages_and_filters_resolved(gh_env, capsys):
    two_pages(gh_env)
    rc, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo")
    lines = out.splitlines()
    assert rc == 0
    assert lines[0] == "PR #7 octo/demo: 2 unresolved of 3 threads"
    assert len(lines) == 3
    assert lines[1].startswith("1. PRRT_1 root=")
    assert lines[2].startswith("2. PRRT_3 ")
    assert "PRRT_2" not in out
    graphql_calls = [c for c in gh_env.calls if "reviewThreads" in "".join(c["argv"])]
    assert len(graphql_calls) == 2
    assert any("cursor=CUR0" in c["argv"] for c in graphql_calls)


def test_threads_all_includes_resolved(gh_env, capsys):
    two_pages(gh_env)
    _, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo", "--all")
    assert "PRRT_2" in out
    assert "src/b.py:-" in out
    assert len(out.splitlines()) == 4


def test_threads_line_format_outdated_and_replies(gh_env, capsys):
    two_pages(gh_env)
    _, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo")
    first, third = out.splitlines()[1:]
    assert first == "1. PRRT_1 root=1010 src/a.py:10 @alice: Please rename this."
    assert third == (
        "2. PRRT_3 root=1030 src/a.py:- outdated @bob: first (+2 replies, last @bob)"
    )


def test_threads_flattens_and_truncates_body(gh_env, capsys):
    body = "line one\n\n  line   two\twith `code`\n" + "x" * 400
    gh_env.configure(
        thread_pages=[[make_thread("PRRT_1", comments=[("alice", body)])]], pr_view={}
    )
    _, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo")
    snippet = out.splitlines()[1].split("@alice: ", 1)[1]
    assert "\n" not in snippet
    assert snippet.startswith("line one line two with `code` xxx")
    assert len(snippet) == 200
    assert snippet.endswith("...")


def test_threads_out_writes_untruncated_json(gh_env, capsys, tmp_path):
    long_body = "word " * 200
    gh_env.configure(
        thread_pages=[[make_thread("PRRT_1", comments=[("alice", long_body)])]],
        pr_view={},
    )
    dest = tmp_path / "threads.json"
    rc, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo", "--out", str(dest))
    assert rc == 0
    saved = json.loads(dest.read_text())
    assert saved["threads"][0]["comments"][0]["body"] == long_body
    assert saved["threads"][0]["root_comment_id"] == 1010
    assert saved["unresolved"] == 1
    assert "..." in out  # compact view is still truncated


def test_threads_json_flag_prints_json_instead(gh_env, capsys):
    two_pages(gh_env)
    rc, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo", "--json")
    data = json.loads(out)
    assert rc == 0
    assert data["total"] == 3 and data["unresolved"] == 2
    assert [t["thread_id"] for t in data["threads"]] == ["PRRT_1", "PRRT_3"]


def test_threads_detects_repo_when_not_given(gh_env, capsys):
    two_pages(gh_env)
    _, out, _ = run(capsys, "threads", "7")
    assert out.startswith("PR #7 octo/demo:")
    assert gh_env.calls[0]["argv"][:2] == ["repo", "view"]


def test_threads_bad_pr_is_exit_2(gh_env, capsys):
    rc, _, err = run(capsys, "threads", "abc", "--repo", "octo/demo")
    assert rc == 2
    assert "PR must be a number" in err
    assert gh_env.calls == []


# ---- apply -----------------------------------------------------------------


def write_plan(tmp_path, items, name="plan.json"):
    path = tmp_path / name
    path.write_text(json.dumps(items))
    return path


def reply_calls(gh_env):
    return [c for c in gh_env.calls if c["argv"][:3] == ["api", "-X", "POST"]]


ROOTS = {"PRRT_1": 11, "PRRT_2": 22, "PRRT_3": 33, "PRRT_4": 44, "PRRT_9": 9}


def seed(gh_env, resolved=(), **extra):
    """Give the fake PR the threads that the apply tests' plans refer to."""
    threads = [
        make_thread(tid, root=root, resolved=tid in resolved)
        for tid, root in ROOTS.items()
    ]
    gh_env.configure(thread_pages=[threads], pr_view={}, **extra)


def writes(gh_env):
    """Calls that change GitHub: reply POSTs and the resolve mutation."""
    return [
        c
        for c in gh_env.calls
        if c["argv"][:3] == ["api", "-X", "POST"] or "threadId=" in " ".join(c["argv"])
    ]


@pytest.mark.parametrize(
    "bad_item",
    [
        {"root_comment_id": 5, "body": "x"},
        {"thread_id": "PRRT_1", "body": "x"},
        {"thread_id": "PRRT_1", "root_comment_id": 5},
        {"thread_id": "PRRT_1", "root_comment_id": 5, "body": "x", "body_file": "a.md"},
        {"thread_id": "PRRT_1", "root_comment_id": 5, "body_file": "missing.md"},
        {"thread_id": "PRRT_1", "root_comment_id": "abc", "body": "x"},
    ],
)
def test_apply_refuses_invalid_plan_without_api_calls(
    gh_env, capsys, tmp_path, bad_item
):
    good = {"thread_id": "PRRT_9", "root_comment_id": 9, "body": "fine"}
    plan = write_plan(tmp_path, [good, bad_item])
    rc, out, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 2
    assert "item 2" in err
    assert out == ""
    assert gh_env.calls == []


def test_apply_success_replies_then_resolves(gh_env, capsys, tmp_path):
    seed(gh_env)
    plan = write_plan(
        tmp_path,
        [
            {"thread_id": "PRRT_1", "root_comment_id": 11, "body": "Fixed in abc123."},
            {
                "thread_id": "PRRT_2",
                "root_comment_id": 22,
                "body": "Won't fix.",
                "resolve": False,
            },
        ],
    )
    rc, out, _ = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 0
    assert out.splitlines() == [
        "PRRT_1 replied https://github.com/octo/demo/pull/7#discussion_r11 resolved=true",
        "PRRT_2 replied https://github.com/octo/demo/pull/7#discussion_r22 resolved=skipped",
    ]
    argvs = [c["argv"] for c in gh_env.calls]
    assert argvs[0][:2] == ["api", "--paginate"]  # pending-review check comes first
    assert "reviewThreads" in " ".join(argvs[1])  # then the plan is checked
    assert argvs[2] == [
        "api",
        "-X",
        "POST",
        "repos/octo/demo/pulls/7/comments/11/replies",
        "--input",
        "-",
    ]
    resolves = [a for a in argvs if "threadId=PRRT_1" in a or "threadId=PRRT_2" in a]
    assert len(resolves) == 1 and "threadId=PRRT_1" in resolves[0]


def test_apply_continues_past_failure_and_exits_1(gh_env, capsys, tmp_path):
    seed(gh_env, fail_reply=["22"], fail_resolve=["PRRT_3"])
    plan = write_plan(
        tmp_path,
        [
            {"thread_id": "PRRT_1", "root_comment_id": 11, "body": "a"},
            {"thread_id": "PRRT_2", "root_comment_id": 22, "body": "b"},
            {"thread_id": "PRRT_3", "root_comment_id": 33, "body": "c"},
            {"thread_id": "PRRT_4", "root_comment_id": 44, "body": "d"},
        ],
    )
    rc, out, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 1
    assert [ln.split()[0] for ln in out.splitlines()] == ["PRRT_1", "PRRT_4"]
    assert all(ln.endswith("resolved=true") for ln in out.splitlines())
    errs = err.splitlines()  # failures go to stderr, successes stay on stdout
    assert errs[0].startswith("PRRT_2 FAILED reply: ")
    assert errs[1].startswith("PRRT_3 FAILED resolve: ")
    assert "discussion_r33" in errs[1]  # tells the caller the reply is already up
    # a failed reply is not followed by a resolve for that thread
    assert not any("threadId=PRRT_2" in c["argv"] for c in gh_env.calls)


def test_apply_body_file_resolves_relative_to_plan(
    gh_env, capsys, tmp_path, monkeypatch
):
    seed(gh_env)
    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / "r1.md").write_text("From file.\n")
    plan = write_plan(
        plans, [{"thread_id": "PRRT_1", "root_comment_id": 11, "body_file": "r1.md"}]
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    rc, _, _ = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 0
    assert json.loads(reply_calls(gh_env)[0]["stdin"]) == {"body": "From file.\n"}


def test_apply_preserves_newlines_and_quotes_on_stdin(gh_env, capsys, tmp_path):
    seed(gh_env)
    body = 'Line one\n\n```py\nprint("hi")\n```\nIt\'s `done`.\n'
    plan = write_plan(
        tmp_path, [{"thread_id": "PRRT_1", "root_comment_id": 11, "body": body}]
    )
    run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    call = reply_calls(gh_env)[0]
    assert json.loads(call["stdin"]) == {"body": body}
    assert body not in " ".join(call["argv"])  # body never rides on argv


def test_apply_dry_run_makes_no_calls(gh_env, capsys, tmp_path):
    plan = write_plan(
        tmp_path,
        [
            {"thread_id": "PRRT_1", "root_comment_id": 11, "body": "a"},
            {
                "thread_id": "PRRT_2",
                "root_comment_id": 22,
                "body": "b",
                "resolve": False,
            },
        ],
    )
    rc, out, _ = run(capsys, "apply", "7", str(plan), "--dry-run")  # no --repo either
    assert rc == 0
    assert gh_env.calls == []
    lines = out.splitlines()
    assert len(lines) == 2
    assert "PRRT_1 DRY-RUN reply+resolve root=11" in lines[0]
    assert "PRRT_2 DRY-RUN reply only root=22" in lines[1]


# ---- status ----------------------------------------------------------------


def pr_view():
    checks = [
        {
            "__typename": "CheckRun",
            "name": "lint",
            "status": "COMPLETED",
            "conclusion": "SUCCESS",
        },
        {
            "__typename": "CheckRun",
            "name": "unit",
            "status": "COMPLETED",
            "conclusion": "FAILURE",
        },
        {
            "__typename": "CheckRun",
            "name": "e2e",
            "status": "IN_PROGRESS",
            "conclusion": "",
        },
        {
            "__typename": "CheckRun",
            "name": "docs",
            "status": "COMPLETED",
            "conclusion": "SKIPPED",
        },
        {
            "__typename": "CheckRun",
            "name": "opt",
            "status": "COMPLETED",
            "conclusion": "NEUTRAL",
        },
        {"__typename": "StatusContext", "context": "ci/legacy", "state": "SUCCESS"},
        {"__typename": "StatusContext", "context": "ci/deploy", "state": "FAILURE"},
        {"__typename": "StatusContext", "context": "ci/wait", "state": "PENDING"},
    ]
    return {
        "number": 7,
        "state": "OPEN",
        "isDraft": False,
        "mergeable": "MERGEABLE",
        "mergeStateStatus": "BLOCKED",
        "reviewDecision": "CHANGES_REQUESTED",
        "headRefOid": "0123456789abcdef",
        "statusCheckRollup": checks,
    }


def test_status_summary_counts_and_names(gh_env, capsys):
    two_pages(gh_env)
    gh_env.configure(thread_pages=gh_env_pages(gh_env), pr_view=pr_view())
    rc, out, _ = run(capsys, "status", "7", "--repo", "octo/demo")
    assert rc == 0
    assert out.splitlines() == [
        "PR #7 OPEN MERGEABLE/BLOCKED review=CHANGES_REQUESTED head=0123456",
        "threads: 2 unresolved",
        "checks: 8 total, 2 pass, 2 fail, 2 pending, 2 skipped",
        "failing: unit, ci/deploy",
        "pending: e2e, ci/wait",
    ]


def gh_env_pages(gh_env):
    return json.loads((gh_env.root / "config.json").read_text())["thread_pages"]


def test_status_omits_empty_name_lines_and_marks_draft(gh_env, capsys):
    view = pr_view()
    view["isDraft"] = True
    view["reviewDecision"] = ""
    view["statusCheckRollup"] = view["statusCheckRollup"][:1]
    gh_env.configure(thread_pages=[[]], pr_view=view)
    _, out, _ = run(capsys, "status", "7", "--repo", "octo/demo")
    lines = out.splitlines()
    assert lines[0] == "PR #7 OPEN draft MERGEABLE/BLOCKED review=NONE head=0123456"
    assert lines[1] == "threads: 0 unresolved"
    assert lines[2] == "checks: 1 total, 1 pass, 0 fail, 0 pending, 0 skipped"
    assert len(lines) == 3


def test_status_caps_names_at_eight(gh_env, capsys):
    view = pr_view()
    view["statusCheckRollup"] = [
        {
            "__typename": "CheckRun",
            "name": f"job{i}",
            "status": "COMPLETED",
            "conclusion": "FAILURE",
        }
        for i in range(11)
    ]
    gh_env.configure(thread_pages=[[]], pr_view=view)
    _, out, _ = run(capsys, "status", "7", "--repo", "octo/demo")
    failing = next(ln for ln in out.splitlines() if ln.startswith("failing:"))
    assert failing.count("job") == 8
    assert failing.endswith("(+3 more)")


def test_status_json(gh_env, capsys):
    two_pages(gh_env)
    gh_env.configure(thread_pages=gh_env_pages(gh_env), pr_view=pr_view())
    rc, out, _ = run(capsys, "status", "7", "--repo", "octo/demo", "--json")
    data = json.loads(out)
    assert rc == 0
    assert data["threads"] == {"unresolved": 2, "total": 3}
    assert data["checks"]["fail"] == 2
    assert data["checks"]["failing"] == ["unit", "ci/deploy"]
    assert data["head"] == "0123456789abcdef"


def test_status_gh_failure_is_exit_1(gh_env, capsys):
    gh_env.configure(thread_pages=[[]])  # no pr_view key: fake gh crashes on it
    rc, _, err = run(capsys, "status", "7", "--repo", "octo/demo")
    assert rc == 1
    assert err.startswith("error:")


# ---- pending-review guard ---------------------------------------------------


def three_item_plan(tmp_path):
    return write_plan(
        tmp_path,
        [
            {"thread_id": f"PRRT_{n}", "root_comment_id": n * 11, "body": f"reply {n}"}
            for n in (1, 2, 3)
        ],
    )


def is_reviews_check(call):
    return call["argv"][:2] == ["api", "--paginate"]


def test_apply_refuses_when_pending_review_exists_before_start(
    gh_env, capsys, tmp_path
):
    seed(gh_env, pending_initial=True)
    plan = three_item_plan(tmp_path)
    rc, out, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 1  # a state problem on GitHub, not bad input
    assert "a pending review exists on PR #7; submit or discard it first" in err
    assert out == ""
    assert len(gh_env.calls) == 1 and is_reviews_check(gh_env.calls[0])
    assert reply_calls(gh_env) == []


def test_apply_stops_when_pending_review_appears_after_reply(gh_env, capsys, tmp_path):
    seed(gh_env, pending_after_replies=2)
    plan = three_item_plan(tmp_path)
    rc, out, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 1
    assert [ln.split()[0] for ln in out.splitlines()] == ["PRRT_1"]
    assert err.splitlines() == [
        (
            "PRRT_2 FAILED pending-review: reply may be inside a pending review "
            "(https://github.com/octo/demo/pull/7#discussion_r22); not resolved"
        ),
        "stopped: 1 items not attempted",
    ]
    assert len(reply_calls(gh_env)) == 2  # third never attempted
    argvs = [" ".join(c["argv"]) for c in gh_env.calls]
    assert any("threadId=PRRT_1" in a for a in argvs)
    assert not any("threadId=PRRT_2" in a for a in argvs)
    assert not any("threadId=PRRT_3" in a for a in argvs)


def test_apply_normal_path_checks_reviews_once_per_item_plus_initial(
    gh_env, capsys, tmp_path
):
    seed(gh_env)
    plan = three_item_plan(tmp_path)
    rc, _, _ = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 0
    kinds = [
        "check" if is_reviews_check(c) else "post"
        for c in gh_env.calls
        if is_reviews_check(c) or c["argv"][:3] == ["api", "-X", "POST"]
    ]
    assert kinds == ["check", "post", "check", "post", "check", "post", "check"]


def test_apply_dry_run_skips_pending_check(gh_env, capsys, tmp_path):
    seed(gh_env, pending_initial=True)
    rc, _, _ = run(capsys, "apply", "7", str(three_item_plan(tmp_path)), "--dry-run")
    assert rc == 0
    assert gh_env.calls == []


def test_apply_stops_when_post_reply_pending_check_fails(gh_env, capsys, tmp_path):
    # the initial check passes (0 replies posted); the check after reply 1 errors
    seed(gh_env, fail_reviews_after_replies=1)
    rc, out, err = run(
        capsys, "apply", "7", str(three_item_plan(tmp_path)), "--repo", "octo/demo"
    )
    assert rc == 1
    assert out == ""
    first, second = err.splitlines()
    assert first.startswith("PRRT_1 FAILED pending-review: could not check")
    assert "discussion_r11" in first and first.endswith("not resolved")
    assert second == "stopped: 2 items not attempted"
    assert len(reply_calls(gh_env)) == 1
    assert not any("threadId=" in " ".join(c["argv"]) for c in gh_env.calls)


# ---- plan checked against the PR's real threads -----------------------------


def test_apply_refuses_unknown_thread_id(gh_env, capsys, tmp_path):
    seed(gh_env)
    plan = write_plan(
        tmp_path, [{"thread_id": "PRRT_nope", "root_comment_id": 11, "body": "x"}]
    )
    rc, _, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 2
    assert "PRRT_nope is not on PR #7" in err
    assert writes(gh_env) == []


def test_apply_refuses_mismatched_root_comment_id(gh_env, capsys, tmp_path):
    seed(gh_env)
    # thread A with the root comment of thread B would reply on B and resolve A
    plan = write_plan(
        tmp_path,
        [
            {"thread_id": "PRRT_1", "root_comment_id": 11, "body": "fine"},
            {"thread_id": "PRRT_2", "root_comment_id": 11, "body": "wrong root"},
        ],
    )
    rc, _, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 2
    assert "item 2: root_comment_id 11 is not the root of PRRT_2 (root is 22)" in err
    assert "item 1" not in err
    assert writes(gh_env) == []


def test_apply_skips_already_resolved_threads(gh_env, capsys, tmp_path):
    seed(gh_env, resolved=["PRRT_1"])
    rc, out, _ = run(
        capsys, "apply", "7", str(three_item_plan(tmp_path)), "--repo", "octo/demo"
    )
    lines = out.splitlines()
    assert rc == 0
    assert lines[0] == "PRRT_1 skipped (already resolved)"
    assert [ln.split()[0] for ln in lines[1:]] == ["PRRT_2", "PRRT_3"]
    assert [c["argv"][3] for c in reply_calls(gh_env)] == [
        "repos/octo/demo/pulls/7/comments/22/replies",
        "repos/octo/demo/pulls/7/comments/33/replies",
    ]


def test_apply_rerun_of_fully_resolved_plan_makes_no_writes(gh_env, capsys, tmp_path):
    seed(gh_env, resolved=["PRRT_1", "PRRT_2", "PRRT_3"])
    rc, out, _ = run(
        capsys, "apply", "7", str(three_item_plan(tmp_path)), "--repo", "octo/demo"
    )
    assert rc == 0
    assert out.count("skipped (already resolved)") == 3
    assert writes(gh_env) == []


@pytest.mark.parametrize("cfg_key", ["resolve_false", "resolve_null"])
def test_apply_unconfirmed_resolve_counts_as_failed(gh_env, capsys, tmp_path, cfg_key):
    seed(gh_env, **{cfg_key: ["PRRT_1"]})
    plan = write_plan(
        tmp_path, [{"thread_id": "PRRT_1", "root_comment_id": 11, "body": "x"}]
    )
    rc, out, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 1
    assert out == ""
    assert err.startswith("PRRT_1 FAILED resolve: ")
    assert "reply already posted" in err


# ---- body_file containment --------------------------------------------------


def test_apply_refuses_body_file_outside_plan_directory(gh_env, capsys, tmp_path):
    secret = tmp_path / "secret.env"
    secret.write_text("TOKEN=abc")
    plans = tmp_path / "plans"
    plans.mkdir()
    (plans / "link.md").symlink_to(secret)
    for n, body_file in enumerate(["../secret.env", str(secret), "link.md"], 1):
        plan = write_plan(
            plans,
            [{"thread_id": "PRRT_1", "root_comment_id": 11, "body_file": body_file}],
            name=f"plan{n}.json",
        )
        rc, out, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
        assert rc == 2, body_file
        assert "inside the plan's directory" in err
        assert out == ""
    assert gh_env.calls == []


def test_apply_refuses_duplicate_thread_ids(gh_env, capsys, tmp_path):
    plan = write_plan(
        tmp_path,
        [
            {"thread_id": "PRRT_1", "root_comment_id": 11, "body": "a"},
            {"thread_id": "PRRT_1", "root_comment_id": 11, "body": "b"},
        ],
    )
    rc, _, err = run(capsys, "apply", "7", str(plan), "--repo", "octo/demo")
    assert rc == 2
    assert "duplicate thread_id PRRT_1" in err
    assert gh_env.calls == []


# ---- robustness of the read paths -------------------------------------------


def test_threads_handles_deleted_user_author(gh_env, capsys):
    thread = make_thread("PRRT_1", comments=[(None, "from a ghost"), ("bob", "reply")])
    gh_env.configure(thread_pages=[[thread]], pr_view={})
    rc, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo")
    assert rc == 0
    assert "@ghost: from a ghost (+1 replies, last @bob)" in out


def test_status_handles_null_status_check_rollup(gh_env, capsys):
    view = pr_view()
    view["statusCheckRollup"] = None
    gh_env.configure(thread_pages=[[]], pr_view=view)
    rc, out, _ = run(capsys, "status", "7", "--repo", "octo/demo")
    assert rc == 0
    assert "checks: 0 total, 0 pass, 0 fail, 0 pending, 0 skipped" in out


def test_graphql_errors_payload_is_clean_exit_1(gh_env, capsys):
    gh_env.configure(
        thread_pages=[[]],
        pr_view={},
        graphql_errors="Could not resolve to a PullRequest",
    )
    rc, out, err = run(capsys, "threads", "7", "--repo", "octo/demo")
    assert rc == 1
    assert out == ""
    assert err == "error: Could not resolve to a PullRequest\n"


def test_threads_reply_count_uses_total_count_beyond_fetched_comments(gh_env, capsys):
    thread = make_thread(
        "PRRT_1", comments=[("alice", "root"), ("bob", "last fetched")]
    )
    thread["comments"]["totalCount"] = 60  # only the first 50 are fetched
    gh_env.configure(thread_pages=[[thread]], pr_view={})
    _, out, _ = run(capsys, "threads", "7", "--repo", "octo/demo")
    assert "(+59 replies, last @bob)" in out


def test_repeated_end_cursor_stops_pagination(gh_env, capsys):
    gh_env.configure(
        thread_pages=[[make_thread("PRRT_1")], []], pr_view={}, loop_cursor=True
    )
    rc, _, err = run(capsys, "threads", "7", "--repo", "octo/demo")
    assert rc == 1
    assert "pagination cursor repeated" in err
    assert len(gh_env.calls) <= 3
