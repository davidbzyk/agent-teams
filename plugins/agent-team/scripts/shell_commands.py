"""shell_commands: the simple commands a Bash command line runs, read in one pass.

Quoted text, comments, redirections, arithmetic and here-document bodies are not commands. What is
inside `$(...)`, backticks, `<(...)` or a subshell is, and so is a here-document fed to a shell.
Nothing is expanded or run: a variable stays as written, and a substitution's output reads as "".
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import count
from pathlib import Path

Scope = tuple[int, ...]  # the subshells a command runs in, outermost first; () is the shell itself
Command = tuple[list[str], Scope]

SHELLS = {"bash", "sh", "zsh"}
# what may stand before a command's own name
PREFIXES = {"env", "exec", "nohup", "time", "command", "!", "{", "if", "then", "elif", "else",
            "while", "until", "do"}  # fmt: skip
WORD_ENDS = " \t\n;|&<>()"
REDIRECT = re.compile(r"<<<|<<-?|&>>?|>>|[<>]&|<>|>\||[<>]")
BACKTICKS = re.compile(r"`((?:\\.|[^`\\])*)`?", re.DOTALL)
ANSI_QUOTED = re.compile(r"\$'((?:\\.|[^'\\])*)'?", re.DOTALL)


def simple_commands(text: str) -> list[Command]:
    """Each simple command in `text` as (words, scope), in the order the shell starts them, with
    leading assignments, wrappers and keywords dropped."""
    out: list[Command] = []
    Reader(text, out, count()).commands(())
    return [(w, scope) for words, scope in out if (w := program(words))]


def program(words: list[str]) -> list[str]:
    i = 0
    while i < len(words) and (
        words[i] in PREFIXES or ("=" in words[i] and not words[i].startswith("-"))
    ):
        i += 1
    return words[i:]


class Reader:
    def __init__(self, text: str, out: list[Command], ids: Iterator[int]) -> None:
        self.text, self.out, self.ids = text, out, ids
        self.i = 0
        # here-documents whose bodies start at the next newline: delimiter, whether it was quoted,
        # whether leading tabs go, and the command they feed
        self.docs: list[tuple[str, bool, bool, list[str]]] = []

    def at(self, s: str) -> bool:
        return self.text.startswith(s, self.i)

    def sub(self, scope: Scope) -> Scope:
        return (*scope, next(self.ids))

    def commands(self, scope: Scope, closer: str = "") -> None:
        """Read commands up to `closer`, or to the end of the text."""
        words: list[str] = []

        def end() -> None:
            nonlocal words
            if words:
                self.out.append((words, scope))
            words = []

        while self.i < len(self.text):
            c = self.text[self.i]
            if c == closer:
                self.i += 1
                break
            if self.at("\\\n"):  # a continued line
                self.i += 2
            elif c in " \t":
                self.i += 1
            elif c == "\n":
                end()
                self.i += 1
                self.bodies(scope)
            elif c == "#":  # a word's own `#` was read with the word, so this starts a comment
                stop = self.text.find("\n", self.i)
                self.i = stop if stop >= 0 else len(self.text)
            elif self.at("<(") or self.at(">("):
                self.i += 2
                self.commands(self.sub(scope), ")")
            elif c in "<>" or self.at("&>"):
                self.redirect(words, scope)
            elif self.at("(("):
                self.i += 2
                self.arithmetic(scope)
            elif c == "(":
                end()
                self.i += 1
                self.commands(self.sub(scope), ")")
            elif c in ";|&)":
                end()
                self.i += 1
            else:
                word = self.word(scope)
                if word.endswith("=") and self.at("("):  # an array: its items are not commands
                    self.i += 1
                    n, inner = len(self.out), self.sub(scope)
                    self.commands(inner, ")")
                    self.out[n:] = [e for e in self.out[n:] if e[1] != inner]
                if not (word.isdigit() and self.text[self.i : self.i + 1] in ("<", ">")):
                    words.append(word)  # else the file descriptor of a redirection
        end()

    def word(self, scope: Scope) -> str:
        got: list[str] = []
        while self.i < len(self.text) and self.text[self.i] not in WORD_ENDS:
            c = self.text[self.i]
            if c == "\\":
                got.append(self.text[self.i + 1 : self.i + 2].replace("\n", ""))
                self.i += 2
            elif c == "'":
                stop = self.text.find("'", self.i + 1)
                stop = stop if stop >= 0 else len(self.text)
                got.append(self.text[self.i + 1 : stop])
                self.i = stop + 1
            elif c == '"':
                self.i += 1
                got.append(self.quoted(scope, '"'))
            elif m := ANSI_QUOTED.match(self.text, self.i):
                got.append(m[1])
                self.i = m.end()
            else:
                got.append(self.char(scope))
        return "".join(got)

    def quoted(self, scope: Scope, closer: str) -> str:
        """Text up to `closer` in which only substitutions are live: inside double quotes or
        `${...}`, or with no `closer` a here-document's body."""
        got: list[str] = []
        while self.i < len(self.text) and self.text[self.i] != closer:
            if self.text[self.i] == "\\":
                got.append(self.text[self.i + 1 : self.i + 2].replace("\n", ""))
                self.i += 2
            else:
                got.append(self.char(scope))
        self.i += 1
        return "".join(got)

    def char(self, scope: Scope) -> str:
        """The next character, or the whole expansion that starts here."""
        if self.at("$(("):
            self.i += 3
            self.arithmetic(scope)
        elif self.at("$("):
            self.i += 2
            self.commands(self.sub(scope), ")")
        elif m := BACKTICKS.match(self.text, self.i):
            self.i = m.end()
            inner = re.sub(r"\\([`\\$])", r"\1", m[1])
            Reader(inner, self.out, self.ids).commands(self.sub(scope))
        elif self.at("${"):
            self.i += 2
            return "${" + self.quoted(scope, "}") + "}"
        else:
            self.i += 1
            return self.text[self.i - 1]
        return ""

    def arithmetic(self, scope: Scope) -> None:
        depth = 2
        while self.i < len(self.text) and depth:
            c = self.char(scope)
            depth += (c == "(") - (c == ")")

    def redirect(self, words: list[str], scope: Scope) -> None:
        m = REDIRECT.match(self.text, self.i)
        assert m
        self.i = m.end()
        while self.text[self.i : self.i + 1] in (" ", "\t"):
            self.i += 1
        start = self.i
        target = self.word(scope)
        raw = self.text[start : self.i]
        if m[0] in ("<<", "<<-") and raw:
            literal = any(q in raw for q in "'\"\\")
            self.docs.append((target, literal, m[0] == "<<-", words))

    def bodies(self, scope: Scope) -> None:
        """Read past the here-document bodies that start here."""
        docs, self.docs = self.docs, []
        for delimiter, literal, tabs, words in docs:
            lines: list[str] = []
            while self.i < len(self.text):
                stop = self.text.find("\n", self.i)
                stop = stop if stop >= 0 else len(self.text)
                line = self.text[self.i : stop]
                self.i = stop + 1
                if (line.lstrip("\t") if tabs else line) == delimiter:
                    break
                lines.append(line)
            body = Reader("\n".join(lines), self.out, self.ids)
            cmd = program(words)
            if cmd and Path(cmd[0]).name in SHELLS and all(a.startswith("-") for a in cmd[1:]):
                body.commands(self.sub(scope))
            elif not literal:
                body.quoted(scope, "")
