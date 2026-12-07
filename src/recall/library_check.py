"""Quality gate for the Markdown library, run before ``recall index`` (audit 2026-12-07).

The converter that turns EPUB/PDF into chapter files lives outside this repo.
On 2026-11-26 it produced 17 near-empty books (chapters lost inside a skipped
section) and reported them as converted; nothing here noticed, and they would
have been indexed as they were. This module checks what is about to be indexed:

* ``empty`` (error): a book directory with no indexable chapter (only front
  matter, as the broken conversions left it): it would silently not exist.
* ``tiny`` (error): a book with less than ``min_book_bytes`` of Markdown. The
  smallest real book in the library had 60 KB; the broken ones had 0-35 KB.
* ``no-metadata`` (warning): a book id missing from ``books_meta.json``, so
  its year and topic filters cannot work.
* ``invisible`` (warning): files carrying invisible or control characters;
  chunking strips them, but a high count points at a converter problem.

Errors stop ``recall index`` for the books they name unless ``--allow-small``
is given; warnings are only printed.
"""

from __future__ import annotations

import os
from collections import defaultdict
from dataclasses import dataclass

from .textutil import INVISIBLE

#: Below this much Markdown a book is treated as a failed conversion.
MIN_BOOK_BYTES = 40 * 1024


@dataclass
class Issue:
    book_id: str
    kind: str  # tiny | no-metadata | invisible
    severity: str  # error | warning
    detail: str


def book_dirs(roots: list[str]) -> set[str]:
    """Book ids (top-level directories) under the library roots."""
    out: set[str] = set()
    for root in roots:
        try:
            names = os.listdir(root)
        except OSError:
            continue
        out |= {n for n in names if not n.startswith(("_", ".")) and os.path.isdir(os.path.join(root, n))}
    return out


def check(
    files: dict,
    meta: dict,
    books: set[str] | None = None,
    min_book_bytes: int | None = None,
    dirs: set[str] | None = None,
) -> list[Issue]:
    """Issues for the books in ``files`` (``{path: SourceFile}``), or only ``books`` if given."""
    if min_book_bytes is None:
        min_book_bytes = MIN_BOOK_BYTES
    sizes: dict[str, int] = defaultdict(int)
    paths: dict[str, list[str]] = defaultdict(list)
    for path, sf in files.items():
        if books is not None and sf.book_id not in books:
            continue
        try:
            sizes[sf.book_id] += os.path.getsize(path)
        except OSError:
            continue
        paths[sf.book_id].append(path)
    issues: list[Issue] = []
    for book in sorted((dirs or set()) - set(sizes)):
        if books is None or book in books:
            issues.append(
                Issue(book, "empty", "error", "no indexable chapter (only front matter?): check the conversion")
            )
    for book in sorted(sizes):
        if sizes[book] < min_book_bytes:
            issues.append(
                Issue(
                    book,
                    "tiny",
                    "error",
                    f"{sizes[book] // 1024} KB of Markdown in {len(paths[book])} files "
                    f"(minimum {min_book_bytes // 1024} KB): check the conversion",
                )
            )
        if meta and book not in meta:
            issues.append(Issue(book, "no-metadata", "warning", "not in books_meta.json: year/topic filters skip it"))
        marked = 0
        for path in paths[book]:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    marked += bool(INVISIBLE.search(f.read()))
            except OSError:
                continue
        if marked:
            issues.append(Issue(book, "invisible", "warning", f"{marked} files with invisible/control characters"))
    return issues


def format_issues(issues: list[Issue]) -> str:
    return "\n".join(f"recall: {i.severity}: {i.book_id}: {i.kind}: {i.detail}" for i in issues)
