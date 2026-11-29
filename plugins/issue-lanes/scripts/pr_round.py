#!/usr/bin/env python3
"""Compact PR review rounds over the `gh` CLI: threads, apply, status.

Exit codes: 0 ok, 1 an API step failed, 2 bad input. Errors go to stderr.
Python 3 stdlib only; every GitHub call shells out to `gh`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

OK, API_FAIL, BAD_INPUT = 0, 1, 2

SNIPPET_CHARS = 200
NAME_LIMIT = 8

THREADS_QUERY = """
query($owner: String!, $repo: String!, $pr: Int!, $cursor: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $pr) {
      reviewThreads(first: 100, after: $cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          isResolved
          isOutdated
          path
          line
          comments(first: 50) {
            totalCount
            nodes {
              id
              databaseId
              author { login }
              body
              createdAt
              url
            }
          }
        }
      }
    }
  }
}
"""

RESOLVE_MUTATION = """
mutation($threadId: ID!) {
  resolveReviewThread(input: {threadId: $threadId}) {
    thread { id isResolved }
  }
}
"""

PR_VIEW_FIELDS = (
    "number,state,isDraft,mergeable,mergeStateStatus,reviewDecision,"
    "headRefOid,statusCheckRollup"
)


class ApiError(Exception):
    """A gh call failed; the message is already short."""


class BadInput(Exception):
    """The caller gave something unusable."""


def short(text: str, limit: int = 160) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= limit else one[: limit - 3] + "..."


def gh(args: list[str], stdin: str | None = None) -> str:
    try:
        proc = subprocess.run(
            ["gh", *args], input=stdin, capture_output=True, text=True, check=False
        )
    except FileNotFoundError:
        raise ApiError("gh not found on PATH") from None
    if proc.returncode != 0:
        raise ApiError(
            short(proc.stderr or proc.stdout or f"gh exited {proc.returncode}")
        )
    return proc.stdout


def gh_json(args: list[str], stdin: str | None = None):
    out = gh(args, stdin)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        raise ApiError(f"gh returned non-JSON: {short(out, 80)}") from None


def graphql(query: str, **variables) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for key, val in variables.items():
        if val is None:
            continue
        flag = "-F" if isinstance(val, int) else "-f"
        args += [flag, f"{key}={val}"]
    data = gh_json(args)
    if data.get("errors"):
        raise ApiError(short(data["errors"][0].get("message", "graphql error")))
    return data


def resolve_repo(repo: str | None) -> str:
    if repo:
        if repo.count("/") != 1 or not all(repo.split("/")):
            raise BadInput(f"--repo must be OWNER/REPO, got {repo!r}")
        return repo
    out = gh(
        ["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"]
    ).strip()
    if "/" not in out:
        raise ApiError("could not determine repo; pass --repo OWNER/REPO")
    return out


def parse_pr(value: str) -> int:
    text = str(value).lstrip("#")
    if not text.isdigit() or int(text) <= 0:
        raise BadInput(f"PR must be a number, got {value!r}")
    return int(text)


def fetch_threads(repo: str, pr: int) -> list[dict]:
    owner, name = repo.split("/")
    threads: list[dict] = []
    cursor = None
    seen: set[str] = set()
    while True:
        data = graphql(THREADS_QUERY, owner=owner, repo=name, pr=pr, cursor=cursor)
        pull = ((data.get("data") or {}).get("repository") or {}).get("pullRequest")
        if not pull:
            raise ApiError(f"PR #{pr} not found in {repo}")
        page = pull["reviewThreads"]
        threads.extend(page.get("nodes") or [])
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return threads
        cursor = info.get("endCursor")
        if not cursor:
            raise ApiError("pagination cursor missing")
        if cursor in seen:
            raise ApiError("pagination cursor repeated; stopping")
        seen.add(cursor)


def shape_thread(raw: dict) -> dict:
    nodes = (raw.get("comments") or {}).get("nodes") or []
    return {
        "thread_id": raw["id"],
        "root_comment_id": nodes[0].get("databaseId") if nodes else None,
        "path": raw.get("path"),
        "line": raw.get("line"),
        "isResolved": bool(raw.get("isResolved")),
        "isOutdated": bool(raw.get("isOutdated")),
        "comment_count": max(
            (raw.get("comments") or {}).get("totalCount") or 0, len(nodes)
        ),
        "comments": [
            {
                "id": c.get("id"),
                "databaseId": c.get("databaseId"),
                "author": (c.get("author") or {}).get("login"),
                "body": c.get("body") or "",
                "createdAt": c.get("createdAt"),
                "url": c.get("url"),
            }
            for c in nodes
        ],
    }


def login(comment: dict) -> str:
    return comment.get("author") or "ghost"


def thread_line(n: int, t: dict) -> str:
    first = t["comments"][0] if t["comments"] else {}
    body = " ".join((first.get("body") or "").split())
    if len(body) > SNIPPET_CHARS:
        body = body[: SNIPPET_CHARS - 3] + "..."
    where = f"{t['path'] or '-'}:{t['line'] if t['line'] is not None else '-'}"
    out = (
        f"{n}. {t['thread_id']} root={t['root_comment_id']} {where}"
        f"{' outdated' if t['isOutdated'] else ''} @{login(first)}: {body}"
    )
    replies = t["comment_count"] - 1
    if replies > 0:
        last = t["comments"][-1] if t["comments"] else {}
        out += f" (+{replies} replies, last @{login(last)})"
    return out


def cmd_threads(args) -> int:
    pr = parse_pr(args.pr)
    repo = resolve_repo(args.repo)
    threads = [shape_thread(t) for t in fetch_threads(repo, pr)]
    unresolved = sum(1 for t in threads if not t["isResolved"])
    shown = threads if args.all else [t for t in threads if not t["isResolved"]]
    payload = {
        "pr": pr,
        "repo": repo,
        "total": len(threads),
        "unresolved": unresolved,
        "threads": shown,
    }
    if args.out:
        Path(args.out).write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
    if args.json:
        print(json.dumps(payload, indent=2))
        return OK
    print(f"PR #{pr} {repo}: {unresolved} unresolved of {len(threads)} threads")
    for n, t in enumerate(shown, 1):
        print(thread_line(n, t))
    return OK


def load_plan(plan_path: Path) -> list[dict]:
    """Validate the whole plan and return items with bodies loaded."""
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise BadInput(f"cannot read plan: {exc.strerror}") from None
    except json.JSONDecodeError as exc:
        raise BadInput(f"plan is not valid JSON: {exc.msg}") from None
    if not isinstance(plan, list) or not plan:
        raise BadInput("plan must be a non-empty JSON list")
    items, problems = [], []
    base = plan_path.parent.resolve()
    seen_threads: set[str] = set()
    for i, raw in enumerate(plan, 1):
        if not isinstance(raw, dict):
            problems.append(f"item {i}: not an object")
            continue
        thread_id, root = raw.get("thread_id"), raw.get("root_comment_id")
        if not isinstance(thread_id, str) or not thread_id:
            problems.append(f"item {i}: missing thread_id")
        elif thread_id in seen_threads:
            problems.append(f"item {i}: duplicate thread_id {thread_id}")
        else:
            seen_threads.add(thread_id)
        if isinstance(root, bool) or not str(root or "").isdigit():
            problems.append(f"item {i}: missing or non-numeric root_comment_id")
        resolve = raw.get("resolve", True)
        if not isinstance(resolve, bool):
            problems.append(f"item {i}: resolve must be true or false")
        has_body, has_file = "body" in raw, "body_file" in raw
        body = None
        if has_body == has_file:
            problems.append(f"item {i}: needs exactly one of body or body_file")
        elif has_body:
            body = raw["body"]
        else:
            # Resolve symlinks and `..`, then require the result to stay inside
            # the plan's directory: a plan must not be able to post ~/.ssh or .env.
            path = (base / str(raw["body_file"])).resolve()
            if not path.is_relative_to(base):
                problems.append(
                    f"item {i}: body_file must be inside the plan's directory: "
                    f"{raw['body_file']}"
                )
            else:
                try:
                    body = path.read_text(encoding="utf-8")
                except OSError:
                    problems.append(
                        f"item {i}: body_file not found: {raw['body_file']}"
                    )
        if body is not None and (not isinstance(body, str) or not body.strip()):
            problems.append(f"item {i}: body is empty")
        items.append(
            {
                "thread_id": thread_id,
                "root": str(root),
                "body": body,
                "resolve": resolve,
            }
        )
    if problems:
        raise BadInput("; ".join(problems))
    return items


def pending_reviews(repo: str, pr: int) -> list[str]:
    """Ids of the caller's PENDING reviews on the PR (only the author sees them)."""
    out = gh(
        [
            "api",
            "--paginate",
            f"repos/{repo}/pulls/{pr}/reviews",
            "--jq",
            '.[] | select(.state=="PENDING") | .id',
        ]
    )
    return out.split()


def check_plan_against_threads(
    items: list[dict], repo: str, pr: int
) -> dict[str, tuple[str, bool]]:
    """Refuse a plan whose thread ids or root comment ids disagree with the PR.

    Returns {thread_id: (root_comment_id, is_resolved)} for the plan's threads.
    """
    known = {}
    for raw in fetch_threads(repo, pr):
        t = shape_thread(raw)
        known[t["thread_id"]] = (str(t["root_comment_id"]), t["isResolved"])
    problems = []
    for i, item in enumerate(items, 1):
        entry = known.get(item["thread_id"])
        if entry is None:
            problems.append(f"item {i}: thread {item['thread_id']} is not on PR #{pr}")
        elif entry[0] != item["root"]:
            problems.append(
                f"item {i}: root_comment_id {item['root']} is not the root of "
                f"{item['thread_id']} (root is {entry[0]})"
            )
    if problems:
        raise BadInput("; ".join(problems))
    return {item["thread_id"]: known[item["thread_id"]] for item in items}


def cmd_apply(args) -> int:
    pr = parse_pr(args.pr)
    items = load_plan(Path(args.plan))
    # A dry run makes no calls at all, so it never asks gh for the repo.
    repo = args.repo or "{owner}/{repo}" if args.dry_run else resolve_repo(args.repo)
    state: dict[str, tuple[str, bool]] = {}
    if not args.dry_run:
        # A state problem, not bad input: the caller must act on GitHub first.
        if pending_reviews(repo, pr):
            raise ApiError(
                f"a pending review exists on PR #{pr}; submit or discard it first"
            )
        state = check_plan_against_threads(items, repo, pr)
    failed = 0
    for index, item in enumerate(items):
        tid = item["thread_id"]
        if not args.dry_run and state[tid][1]:
            print(f"{tid} skipped (already resolved)")
            continue
        if args.dry_run:
            action = "reply+resolve" if item["resolve"] else "reply only"
            print(
                f"{tid} DRY-RUN {action} root={item['root']} "
                f"POST repos/{repo}/pulls/{pr}/comments/{item['root']}/replies "
                f"({len(item['body'])} chars)"
            )
            continue
        try:
            reply = gh_json(
                [
                    "api",
                    "-X",
                    "POST",
                    f"repos/{repo}/pulls/{pr}/comments/{item['root']}/replies",
                    "--input",
                    "-",
                ],
                stdin=json.dumps({"body": item["body"]}),
            )
            url = reply.get("html_url") or "-"
        except ApiError as exc:
            failed += 1
            print(f"{tid} FAILED reply: {exc}", file=sys.stderr)
            continue
        # A reply can land inside a pending review and stay invisible; resolving
        # its thread would then hide the feedback. Never resolve past this point.
        try:
            hidden = bool(pending_reviews(repo, pr))
            reason = "reply may be inside a pending review"
        except ApiError as exc:
            hidden, reason = True, f"could not check for a pending review: {exc}"
        if hidden:
            print(
                f"{tid} FAILED pending-review: {reason} ({url}); not resolved",
                file=sys.stderr,
            )
            print(
                f"stopped: {len(items) - index - 1} items not attempted",
                file=sys.stderr,
            )
            return API_FAIL
        if not item["resolve"]:
            print(f"{tid} replied {url} resolved=skipped")
            continue
        try:
            data = graphql(RESOLVE_MUTATION, threadId=tid)
            payload = (data.get("data") or {}).get("resolveReviewThread") or {}
            thread = payload.get("thread")
            if not thread:
                raise ApiError("resolve returned no thread")
            if not thread.get("isResolved"):
                raise ApiError("thread still unresolved after resolve")
            print(f"{tid} replied {url} resolved=true")
        except ApiError as exc:
            failed += 1
            print(
                f"{tid} FAILED resolve: {exc} (reply already posted: {url})",
                file=sys.stderr,
            )
    return API_FAIL if failed else OK


def classify_check(item: dict) -> tuple[str, str]:
    """Return (bucket, name) for a CheckRun or StatusContext rollup item."""
    if item.get("__typename") == "StatusContext" or (
        "state" in item and "status" not in item
    ):
        name = item.get("context") or "status"
        state = (item.get("state") or "").upper()
        if state == "SUCCESS":
            return "pass", name
        if state in ("FAILURE", "ERROR"):
            return "fail", name
        return "pending", name
    name = item.get("name") or "check"
    if (item.get("status") or "").upper() != "COMPLETED":
        return "pending", name
    conclusion = (item.get("conclusion") or "").upper()
    if conclusion == "SUCCESS":
        return "pass", name
    if conclusion in ("NEUTRAL", "SKIPPED"):
        return "skipped", name
    return "fail", name


def summarize_checks(rollup: list[dict]) -> dict:
    buckets = {"pass": [], "fail": [], "pending": [], "skipped": []}
    for item in rollup or []:
        bucket, name = classify_check(item)
        buckets[bucket].append(name)
    return {
        "total": sum(len(v) for v in buckets.values()),
        "pass": len(buckets["pass"]),
        "fail": len(buckets["fail"]),
        "pending": len(buckets["pending"]),
        "skipped": len(buckets["skipped"]),
        "failing": buckets["fail"],
        "pending_names": buckets["pending"],
    }


def cmd_status(args) -> int:
    pr = parse_pr(args.pr)
    repo = resolve_repo(args.repo)
    view = gh_json(["pr", "view", str(pr), "--repo", repo, "--json", PR_VIEW_FIELDS])
    threads = fetch_threads(repo, pr)
    unresolved = sum(1 for t in threads if not t.get("isResolved"))
    checks = summarize_checks(view.get("statusCheckRollup"))
    data = {
        "pr": view.get("number", pr),
        "repo": repo,
        "state": view.get("state"),
        "isDraft": bool(view.get("isDraft")),
        "mergeable": view.get("mergeable"),
        "mergeStateStatus": view.get("mergeStateStatus"),
        "reviewDecision": view.get("reviewDecision") or "NONE",
        "head": view.get("headRefOid") or "",
        "threads": {"unresolved": unresolved, "total": len(threads)},
        "checks": checks,
    }
    if args.json:
        print(json.dumps(data, indent=2))
        return OK
    draft = " draft" if data["isDraft"] else ""
    print(
        f"PR #{data['pr']} {data['state']}{draft} "
        f"{data['mergeable']}/{data['mergeStateStatus']} "
        f"review={data['reviewDecision']} head={data['head'][:7]}"
    )
    print(f"threads: {unresolved} unresolved")
    print(
        f"checks: {checks['total']} total, {checks['pass']} pass, {checks['fail']} fail, "
        f"{checks['pending']} pending, {checks['skipped']} skipped"
    )
    for label, names in (
        ("failing", checks["failing"]),
        ("pending", checks["pending_names"]),
    ):
        if names:
            extra = (
                f" (+{len(names) - NAME_LIMIT} more)" if len(names) > NAME_LIMIT else ""
            )
            print(f"{label}: {', '.join(names[:NAME_LIMIT])}{extra}")
    return OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pr_round.py", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("pr", help="PR number")
        p.add_argument("--repo", help="OWNER/REPO (default: current repo via gh)")

    p = sub.add_parser("threads", help="list review threads, one line each")
    common(p)
    p.add_argument("--all", action="store_true", help="include resolved threads")
    p.add_argument("--json", action="store_true", help="print full JSON instead")
    p.add_argument("--out", metavar="FILE", help="write full thread JSON to FILE")
    p.set_defaults(func=cmd_threads)

    p = sub.add_parser("apply", help="post replies and resolve threads from a plan")
    common(p)
    p.add_argument("plan", help="PLAN.json")
    p.add_argument("--dry-run", action="store_true", help="make no API calls")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("status", help="PR state, threads and checks in a few lines")
    common(p)
    p.add_argument("--json", action="store_true", help="print JSON")
    p.set_defaults(func=cmd_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except BadInput as exc:
        print(f"error: {exc}", file=sys.stderr)
        return BAD_INPUT
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return API_FAIL


if __name__ == "__main__":
    sys.exit(main())
