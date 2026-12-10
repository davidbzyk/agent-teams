#!/usr/bin/env python3
"""A GitHub issue's attached images, for a seat's Stop 0.

  issue_images.py <issue number> [--repo OWNER/NAME]

An issue's author writes its text, links included, so no link from it is typed into a shell. This
reads the issue and its comments with `gh`, keeps the links GitHub itself hosts
(https://github.com/user-attachments/...), parsed rather than matched as text, and fetches each
with the GitHub token in a header, the link passed as data. The token goes to github.com alone: a
redirect to another host is followed without it. Other links are listed, never fetched. The images
go to a new folder only you can read, outside the run folder a board may serve; prints each file.

Exit codes: 0 ok, 1 gh or a download failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

HOST, PREFIX = "github.com", "/user-attachments/"
LINK = re.compile(r"https?://[^\s<>()\[\]\"'`]+")


def links(texts: list[str]) -> tuple[list[str], list[str]]:
    """The issue's links, split into GitHub's own attachments and every other link, each once."""
    own: list[str] = []
    other: list[str] = []
    for text in texts:
        for url in LINK.findall(text):
            try:
                parts = urlsplit(url)
                mine = parts.scheme == "https" and parts.hostname == HOST and parts.port is None
            except ValueError:  # a malformed link, such as a port that is no number: not fetched
                mine = False
            to = own if mine and parts.path.startswith(PREFIX) and not parts.username else other
            if url not in to:
                to.append(url)
    return own, other


def file_name(url: str, n: int) -> str:
    """A safe name for the n-th attachment: its last path part, kept to letters, digits, . _ -"""
    last = re.sub(r"[^A-Za-z0-9._-]", "_", urlsplit(url).path.rsplit("/", 1)[-1]).lstrip(".")
    return f"{n:02d}-{last or 'attachment'}"


class NoTokenAway(urllib.request.HTTPRedirectHandler):
    """Follow a redirect, but drop the token when it leaves github.com."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urlsplit(newurl).hostname != HOST:
            new.remove_header("Authorization")
        return new


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="issue_images.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("issue", help="the issue's number")
    p.add_argument("--repo", help="OWNER/NAME, else gh's own")
    args = p.parse_args(argv)
    if not args.issue.isdigit():
        print("issue_images.py: give the issue's number", file=sys.stderr)
        return 2
    view = ["gh", "issue", "view", args.issue, "--json", "body,comments", *(["--repo", args.repo] if args.repo else [])]
    try:
        issue = json.loads(subprocess.run(view, capture_output=True, text=True, check=True).stdout)
        token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError, ValueError) as e:
        print(f"issue_images.py: gh failed: {getattr(e, 'stderr', '') or e}", file=sys.stderr)
        return 1
    own, other = links([issue.get("body") or "", *((c.get("body") or "") for c in issue.get("comments") or [])])
    out = Path(tempfile.mkdtemp(prefix=f"issue-{args.issue}-images-"))  # mode 0700
    opener = urllib.request.build_opener(NoTokenAway)
    failed = 0
    for n, url in enumerate(own, 1):
        req = urllib.request.Request(url, headers={"Authorization": f"token {token}"})
        try:
            with opener.open(req, timeout=60) as r:
                (out / file_name(url, n)).write_bytes(r.read())
            print(out / file_name(url, n))
        except OSError as e:
            print(f"issue_images.py: {url}: {e}", file=sys.stderr)
            failed = 1
    for url in other:
        print(f"not fetched (not a GitHub attachment): {url!r}")
    return failed


if __name__ == "__main__":
    sys.exit(main())
