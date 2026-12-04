"""Reading fenced layout trees (`├──` / `└──`) for the doc references ratchet, in both directions.

Stale: an entry the tree names that does not exist under its root. Omitted: in a tree its fence marks as a
complete listing (` ```tree complete `), a tracked direct child of the root, or of a folder the tree lists
something inside, that the tree does not name. An unmarked tree is never read for omissions: trees are
routinely partial on purpose.

Vendor-verbatim (manifest key `doc_refs_trees`), stdlib-only, no import of the ratchet. It sits in its own
folder beside `doc_refs_ratchet.py`. The exact rules: docs/doc-refs-ratchet.md.
"""

from __future__ import annotations

import re
from collections.abc import Set
from dataclasses import dataclass

#: Info strings of a fence that can hold a layout tree; a `python` or `mermaid` fence never does.
_TREE_INFO = frozenset({"", "text", "txt", "tree", "plain", "plaintext"})
#: The info-string word, after the language, that claims the tree lists everything.
_COMPLETE_WORD = "complete"
#: The two-dash connector is required: a one-dash `└─` is a DOM or flow diagram, not a file tree.
_TREE_ENTRY = re.compile(r"^(?P<lead>[ \t>│]*)[├└]── +(?P<rest>\S.*)$")
_TREE_LEAD = re.compile(r"^[ \t>│]*")
_TREE_NAME = re.compile(r"^[\w.@+-]+(?:/[\w.@+-]+)*/?$")


@dataclass(frozen=True)
class Hit:
    line: int
    path: str  # repo-relative
    text: str  # the doc line, for messages


@dataclass(frozen=True)
class Reading:
    """What one fenced tree says about disk. An unanchored tree reports nothing and checks nothing."""

    anchored: bool
    stale: tuple[Hit, ...] = ()
    omitted: tuple[Hit, ...] = ()
    unchecked: int = 0  # folders of a complete tree holding an entry that cannot be read


def may_hold_tree(info: str) -> bool:
    return (info.split() or [""])[0].lower() in _TREE_INFO


def is_complete(info: str) -> bool:
    return may_hold_tree(info) and _COMPLETE_WORD in (word.lower() for word in info.split()[1:])


def _join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name


def _name(token: str) -> str | None:
    """The path a token names, or None if it is not a plain path."""
    if not _TREE_NAME.match(token) or any(re.fullmatch(r"\.+", seg) for seg in token.split("/")):
        return None
    return token.rstrip("/")


def _alternates(rest: str) -> list[str]:
    """The further names of `a.bat / b.bat / c.bat`: named by the tree, though only the first is resolved."""
    tokens = rest.split()
    found = []
    for i in range(1, len(tokens) - 1, 2):
        if tokens[i] != "/":
            break
        name = _name(tokens[i + 1])
        if name is not None:
            found.append(name)
    return found


def _root(block: list[tuple[int, str]], dirs: Set[str]) -> tuple[str, tuple[int, str] | None]:
    """(the tracked folder the first line names, else the repo root ``; that label line, if there is one)."""
    for no, raw in block:
        if _TREE_ENTRY.match(raw):
            break
        label = _TREE_LEAD.sub("", raw).strip()
        if label:
            token = label.split()[0].replace("\\", "/").removeprefix("./").strip("/")
            return (token if token in dirs else ""), (no, label)
    return "", None


def _children(folder: str, files: Set[str]) -> set[str]:
    """The tracked direct children of a folder, as repo-relative paths."""
    prefix = f"{folder}/" if folder else ""
    return {prefix + f[len(prefix):].split("/", 1)[0] for f in files if f.startswith(prefix)}


def read_tree(block: list[tuple[int, str]], files: Set[str], dirs: Set[str], opened: tuple[int, str],
              complete: bool = False) -> Reading | None:
    """One fenced block read against the tracked `files` and `dirs`; None when it is not a tree.

    Depth is the connector's column. A placeholder or missing entry takes its subtree with
    it (a gone folder cannot be resolved below). A tree whose top level matches nothing on
    disk is another repo's tree, an excerpt or a diagram: unanchored. `opened` is the fence's
    own line, where a complete tree with no root label reports what its root omits.
    """
    entries = [(no, raw, m) for no, raw in block if (m := _TREE_ENTRY.match(raw))]
    if len(entries) < (1 if complete else 2):  # one line is a whole listing only when the fence says so
        return None
    base, label = _root(block, dirs)
    stack: list[tuple[int, str | None]] = []  # (connector column, path; None = unresolvable)
    stale: list[Hit] = []
    anchored = False
    where = {base: label or opened}  # every path the tree names -> the line naming it
    listed = {base}  # folders the tree names something inside
    unreadable: set[str] = set()  # folders with an entry that is not a plain path
    for no, raw, m in entries:
        col = len(m["lead"])
        while stack and stack[-1][0] >= col:
            stack.pop()
        parent = stack[-1][1] if stack else base
        name = _name(m["rest"].split()[0])
        path = None if parent is None or name is None else _join(parent, name)
        found = path is not None and (path in files or path in dirs)
        anchored = anchored or (not stack and found)
        if path is not None and not found:
            stale.append(Hit(no, path, raw.strip()))
        if parent is not None:
            if name is None:
                unreadable.add(parent)
            else:
                for spelled in (name, *_alternates(m["rest"])):
                    folder = parent
                    for segment in spelled.split("/"):  # `a/b/c` names `a` and `a/b` on the way down
                        listed.add(folder)
                        folder = _join(folder, segment)
                        where.setdefault(folder, (no, raw.strip()))
        stack.append((col, path if found else None))
    if not anchored:
        return Reading(False)
    if not complete:
        return Reading(True, tuple(stale))
    checked = listed & ({""} | set(dirs))
    omitted = [
        Hit(where[folder][0], child, where[folder][1])
        for folder in sorted(checked - unreadable)
        for child in sorted(_children(folder, files) - where.keys())
    ]
    return Reading(True, tuple(stale), tuple(omitted), len(checked & unreadable))
