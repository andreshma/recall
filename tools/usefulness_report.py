"""Measure whether the hook's injections are used by Claude.

    .venv\\Scripts\\python.exe -I tools\\usefulness_report.py [--since 2026-12-14] [--root PATH ...] [--json]

Pass ``--root`` once per Claude install (Windows and WSL keep separate
transcripts); the summary adds them up and ``by_root`` splits them.

``shadow.log`` says how often the hook injects, not whether the passages help.
Claude Code transcripts (``~/.claude/projects/*/*.jsonl``) keep both the
injected ``<recall_books>`` block and the answer that followed, so each
injected turn is classified:

* ``cited``: the answer names an injected book (title, authors or folder).
* ``searched``: no citation, but Claude called ``recall_books_search`` or
  ``recall_books_read`` in that turn (the injection led to a deeper search).
* ``ignored``: neither.

It also counts *proactive* searches: turns without an injection in which
Claude searched the books on its own (the "design, analysis and diagnosis"
rule). Everything is read locally; the report prints book names and counts,
never prompt or answer text.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

#: One injected passage, as ``render`` in ``recall_hook.py`` writes it:
#: ``[n] Book (Authors) — chapter — section (year, p. N) | folder/file.md:a-b | cos=0.81``.
SOURCE = re.compile(r"^\[\d+\] (?P<where>.+?) \| (?P<path>[^|]+?):\d+-\d+ \| cos=", re.M)
#: ``(2022)``, ``(2022, p. 3)`` or ``(p. ~3)`` appended to the last part of ``where``.
YEAR_PAGE = re.compile(r"\s*\((?:\d{4}|\d{4}, p\. [^)]*|p\. [^)]*)\)$")
AUTHORS = re.compile(r"^(?P<title>.*?)\s*\((?P<authors>[^()]*)\)$")
#: Names shorter than this are not matched in answers: a bare surname such as
#: "Barry" or a one-word title would count unrelated text as a citation.
MIN_NAME = 10
RECALL_TOOLS = ("recall_books_search", "recall_books_read")


def parse_sources(text: str) -> list[dict[str, str]]:
    """Books injected in one ``<recall_books>`` block, one entry per book.

    Args:
        text: The hook's additionalContext.

    Returns:
        Dicts with ``book`` (library folder), ``title`` (before any subtitle)
        and ``authors`` (may be empty), in injection order.
    """
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in SOURCE.finditer(text):
        parts = [p for p in re.split(r"[\\/]+", m.group("path").strip()) if p]
        book = parts[-2] if len(parts) >= 2 else (parts[0].rsplit(".", 1)[0] if parts else "")
        head = YEAR_PAGE.sub("", m.group("where").split(" — ")[0].strip())
        a = AUTHORS.match(head)
        title, authors = (a.group("title"), a.group("authors")) if a else (head, "")
        if not book or book.lower() in seen:
            continue
        seen.add(book.lower())
        out.append({"book": book, "title": title.split(":")[0].strip(), "authors": authors.strip()})
    return out


def cited(source: dict[str, str], answer: str) -> bool:
    """Whether ``answer`` names the injected book.

    Args:
        source: One entry of :func:`parse_sources`.
        answer: Claude's text for the turn.

    Returns:
        True if the title, authors or folder name appears (case-insensitive).
    """
    low = answer.lower()
    names = (source.get("title", ""), source.get("authors", ""), source.get("book", ""))
    return any(len(n) >= MIN_NAME and n.lower() in low for n in names)


def _content(row: dict[str, Any]) -> Any:
    msg = row.get("message")
    return msg.get("content") if isinstance(msg, dict) else None


def _is_prompt(row: dict[str, Any]) -> bool:
    """A prompt the user typed, not a tool result or a meta row."""
    if row.get("type") != "user" or row.get("isMeta"):
        return False
    c = _content(row)
    if isinstance(c, str):
        return True
    if isinstance(c, list):
        kinds = {b.get("type") for b in c if isinstance(b, dict)}
        return "text" in kinds and "tool_result" not in kinds
    return False


def _injection(row: dict[str, Any]) -> str | None:
    att = row.get("attachment")
    if row.get("type") != "attachment" or not isinstance(att, dict):
        return None
    if att.get("hookEvent") != "UserPromptSubmit":
        return None
    c = att.get("content")
    text = "\n".join(x if isinstance(x, str) else str(x.get("text", "")) for x in c) if isinstance(c, list) else str(c)
    return text if "<recall_books" in text else None


def _close(turn: dict[str, Any]) -> dict[str, Any]:
    used_tools = any(t.endswith(RECALL_TOOLS) for t in turn["tools"])
    per_book = {}
    for s in turn["sources"]:
        per_book[s["book"]] = "cited" if cited(s, turn["text"]) else "searched" if used_tools else "ignored"
    if turn["sources"]:
        vals = per_book.values()
        turn["outcome"] = "cited" if "cited" in vals else "searched" if used_tools else "ignored"
    else:
        turn["outcome"] = "proactive" if used_tools else None
    turn["per_book"] = per_book
    del turn["text"]  # never kept past classification
    return turn


def scan_file(path: Path, since: str | None = None) -> list[dict[str, Any]]:
    """Turns of one transcript, classified.

    Args:
        path: A ``.jsonl`` transcript.
        since: ISO date or datetime; earlier turns are dropped.

    Returns:
        One dict per prompt with ``ts``, ``sources``, ``tools``, ``outcome``
        and ``per_book``.
    """
    turns: list[dict[str, Any]] = []
    turn: dict[str, Any] | None = None
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            if _is_prompt(row):
                if turn is not None:
                    turns.append(_close(turn))
                turn = {"ts": str(row.get("timestamp", "")), "sources": [], "tools": [], "text": ""}
                continue
            if turn is None:
                continue
            inj = _injection(row)
            if inj is not None:
                known = {s["book"] for s in turn["sources"]}
                turn["sources"] += [s for s in parse_sources(inj) if s["book"] not in known]
            elif row.get("type") == "assistant" and isinstance(_content(row), list):
                for b in _content(row):
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text":
                        turn["text"] += "\n" + str(b.get("text", ""))
                    elif b.get("type") == "tool_use":
                        turn["tools"].append(str(b.get("name", "")))
    if turn is not None:
        turns.append(_close(turn))
    return [t for t in turns if not since or t["ts"] >= since]


def scan(root: Path, since: str | None = None) -> list[dict[str, Any]]:
    """All main-session transcripts under ``root`` (subagent files are skipped)."""
    out: list[dict[str, Any]] = []
    for p in sorted(root.rglob("*.jsonl")):
        if "subagents" in p.parts:
            continue
        out += scan_file(p, since)
    return out


def summarize(turns: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts per outcome and per book.

    ``useful_rate`` is (cited + searched) / injections; ``None`` when there
    were no injections.
    """
    inj = [t for t in turns if t["sources"]]
    c = Counter(t["outcome"] for t in inj)
    by_book: dict[str, dict[str, int]] = {}
    for t in inj:
        for book, outcome in t["per_book"].items():
            by_book.setdefault(book, {"cited": 0, "searched": 0, "ignored": 0})[outcome] += 1
    n = len(inj)
    return {
        "turns": len(turns),
        "injections": n,
        "cited": c["cited"],
        "searched": c["searched"],
        "ignored": c["ignored"],
        "useful_rate": round((c["cited"] + c["searched"]) / n, 3) if n else None,
        "cite_rate": round(c["cited"] / n, 3) if n else None,
        "proactive_searches": sum(1 for t in turns if t["outcome"] == "proactive"),
        "by_book": by_book,
        "by_root": _by_root(turns),
    }


def _by_root(turns: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Turns, injections and proactive searches per transcript root, in order seen."""
    out: dict[str, dict[str, int]] = {}
    for t in turns:
        r = out.setdefault(t.get("root", ""), {"turns": 0, "injections": 0, "proactive_searches": 0})
        r["turns"] += 1
        r["injections"] += bool(t["sources"])
        r["proactive_searches"] += t["outcome"] == "proactive"
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument(
        "--root",
        type=Path,
        action="append",
        help="transcripts folder; repeat it to add up several Claude installs (e.g. Windows and WSL)."
        " Default: ~/.claude/projects",
    )
    ap.add_argument("--since", help="ISO date, e.g. 2026-12-14")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    roots: list[Path] = args.root or [Path.home() / ".claude" / "projects"]
    missing = [r for r in roots if not r.is_dir()]
    if missing:
        # A wrong path must not pass for "no usage there".
        print("no transcripts at " + ", ".join(map(str, missing)), file=sys.stderr)
        return 1
    turns: list[dict[str, Any]] = []
    for r in roots:
        turns += [{**t, "root": str(r)} for t in scan(r, args.since)]
    s = summarize(turns)
    if args.json:
        print(json.dumps(s, indent=1, ensure_ascii=False))
        return 0
    print(f"turns {s['turns']}  injections {s['injections']}  proactive searches {s['proactive_searches']}")
    if len(roots) > 1:
        for r, v in s["by_root"].items():
            print(f"  {r}: turns {v['turns']}  injections {v['injections']}  proactive {v['proactive_searches']}")
    if s["injections"]:
        print(
            f"cited {s['cited']}  searched {s['searched']}  ignored {s['ignored']}"
            f"  useful {s['useful_rate']:.0%}  cited {s['cite_rate']:.0%}"
        )
        print("book                                              cited searched ignored")
        rank = sorted(s["by_book"].items(), key=lambda kv: -sum(kv[1].values()))
        for book, v in rank[:20]:
            print(f"{book[:48]:<48}  {v['cited']:>5} {v['searched']:>8} {v['ignored']:>7}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
