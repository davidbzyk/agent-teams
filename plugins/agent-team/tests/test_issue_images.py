"""issue_images: an issue's attachments fetched with no link typed into a shell."""

from __future__ import annotations

import json
import stat
import sys
import urllib.request
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import issue_images


def test_only_githubs_own_attachments_are_fetched():
    own, other = issue_images.links([
        "see https://github.com/user-attachments/assets/a1 and https://github.com/user-attachments/assets/a1",
        "![x](https://github.com/user-attachments/assets/b2) https://github.com.evil.example/user-attachments/c",
        "http://github.com/user-attachments/d https://github.com:8443/user-attachments/e",
        "https://me@github.com/user-attachments/f https://example.com/g.png https://github.com/o/r/issues/1",
        "https://github.com:bad/user-attachments/h https://github.com/user-attachments/assets/i3",
    ])
    assert own == [  # a malformed link is skipped, and the links after it still read
        "https://github.com/user-attachments/assets/a1",
        "https://github.com/user-attachments/assets/b2",
        "https://github.com/user-attachments/assets/i3",
    ]
    assert "https://github.com:bad/user-attachments/h" in other
    assert "https://github.com.evil.example/user-attachments/c" in other
    assert {"http://github.com/user-attachments/d", "https://github.com:8443/user-attachments/e"} <= set(other)
    assert "https://me@github.com/user-attachments/f" in other and "https://example.com/g.png" in other


def test_a_file_name_stays_in_the_folder():
    assert issue_images.file_name("https://github.com/user-attachments/assets/shot.png", 1) == "01-shot.png"
    assert issue_images.file_name("https://github.com/user-attachments/..", 2) == "02-attachment"
    assert "/" not in issue_images.file_name("https://github.com/user-attachments/a%2F..%2Fb", 3)


def test_the_token_is_dropped_on_a_redirect_away_from_github():
    handler = issue_images.NoTokenAway()
    req = urllib.request.Request("https://github.com/user-attachments/assets/a", headers={"Authorization": "token t"})
    away = handler.redirect_request(req, None, 302, "Found", {}, "https://images.example/a.png")
    home = handler.redirect_request(req, None, 302, "Found", {}, "https://github.com/user-attachments/assets/b")
    assert not away.has_header("Authorization")
    assert home.get_header("Authorization") == "token t"


def test_a_link_that_is_no_attachment_is_listed_not_fetched(tmp_path, monkeypatch, capsys):
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    issue = {"body": "broken: https://evil.example/$(gh auth token)", "comments": [{"body": "same"}]}
    gh.write_text("#!/bin/sh\nif [ \"$1\" = auth ]; then echo tok; else cat <<'EOF'\n" + json.dumps(issue) + "\nEOF\nfi\n")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{gh.parent}:/usr/bin:/bin")
    monkeypatch.setattr(issue_images.tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    assert issue_images.main(["7"]) == 0
    out = capsys.readouterr().out
    assert "not fetched (not a GitHub attachment): 'https://evil.example/$'" in out
    [folder] = (tmp_path / "tmp").iterdir()  # images go to a fresh folder only the user can read
    assert folder.name.startswith("issue-7-images-") and stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert "tok" not in out and not any(folder.iterdir())


def test_an_issue_that_is_not_a_number_is_refused(capsys):
    assert issue_images.main(["$(id)"]) == 2
