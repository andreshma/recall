"""Library quality gate and fence-aware chunking (audit 2026-12-07, findings #4 and #9).

On 2026-11-26 the external converter produced 17 near-empty books and reported
them as converted; nothing stopped them from being indexed. And "# comment"
lines inside code listings were parsed as headings, opening bogus sections.
"""

import json
from types import SimpleNamespace

from conftest import para, write_library

from recall import cli, library_check
from recall.chunking import chunk_markdown
from recall.indexer import discover

# -- quality gate ---------------------------------------------------------------


def _tiny_book(md, name="libro-vacio"):
    d = md / name
    d.mkdir(parents=True)
    (d / "01-front-matter.md").write_text("# Libro — Front matter\n\n" + para("cover", 300), encoding="utf-8")
    return name


def test_a_near_empty_book_is_an_error_and_metadata_gaps_are_warnings(tmp_path):
    md = write_library(tmp_path / "books")  # returns the _md root
    tiny = _tiny_book(md)
    small = md / "libro-corto"
    small.mkdir()
    (small / "01-chapter-1.md").write_text("# C — Ch\n\n" + para("short book", 1500), encoding="utf-8")
    found, _ = discover({"books": {"roots": [str(md)]}})
    dirs = library_check.book_dirs([str(md)])
    issues = library_check.check(found, {"learning-ddd": {}}, min_book_bytes=4096, dirs=dirs)
    by = {(i.book_id, i.kind): i.severity for i in issues}
    assert by[(tiny, "empty")] == "error"  # only front matter: nothing would be indexed
    assert by[("libro-corto", "tiny")] == "error"
    assert by[("sre-google", "no-metadata")] == "warning"
    assert ("learning-ddd", "no-metadata") not in by
    only = library_check.check(found, {}, books={"learning-ddd"}, min_book_bytes=4096)
    assert {i.book_id for i in only} <= {"learning-ddd"}


def test_invisible_characters_in_the_source_are_reported(tmp_path):
    root = tmp_path / "books"
    d = root / "_md" / "pragmatic"
    d.mkdir(parents=True)
    zwsp = chr(0x200B)
    (d / "01-ch.md").write_text("# P — Ch\n\n" + para("code" + zwsp + " listing", 5000), encoding="utf-8")
    found, _ = discover({"books": {"roots": [str(root / "_md")]}})
    issues = library_check.check(found, {"pragmatic": {}}, min_book_bytes=1024)
    assert [(i.kind, i.detail) for i in issues] == [("invisible", "1 files with invisible/control characters")]


def test_recall_index_refuses_new_tiny_books_unless_allowed(tmp_path, home, monkeypatch, capsys):
    md = write_library(tmp_path / "books")
    _tiny_book(md)
    (home / "config.json").write_text(json.dumps({"collections": {"books": {"roots": [str(md)]}}}))
    monkeypatch.setattr(library_check, "MIN_BOOK_BYTES", 512)  # the synthetic books are 0.9-4.9 KB
    args = SimpleNamespace(
        root=None, dml_device=None, cpu=False, rebuild=False, rechunk=False, limit_files=None, allow_small=False
    )
    assert cli.cmd_index(args) == 2
    err = capsys.readouterr().err
    assert "failed conversions: libro-vacio" in err and "empty" in err


# -- fence-aware chunking -------------------------------------------------------


def test_comments_in_code_blocks_are_not_headings_and_keep_their_lines():
    code = "```bash\n# install the dependencies\npip install -r requirements.txt\n\n# run the tests\npytest -q\n```"
    text = (
        "# Book — Chapter\n\n## Setup\n\n" + para("Before running the suite, install everything.", 400) + "\n\n" + code
    )
    chunks = chunk_markdown(text, "Book", target=900, max_chars=1000, min_chars=450)
    assert {c.section for c in chunks} == {"Setup"}  # no "install the dependencies" section
    joined = "\n".join(c.text for c in chunks)
    assert "# install the dependencies\npip install -r requirements.txt" in joined


def test_long_code_blocks_split_at_line_boundaries_and_unclosed_fences_run_to_the_end():
    lines = "\n".join(f"value_{i} = compute({i})  # step {i}" for i in range(120))
    text = "# Book — Chapter\n\n## Listing\n\n```python\n" + lines + "\n"  # never closed
    chunks = chunk_markdown(text, "Book", target=900, max_chars=1000, min_chars=450)
    assert len(chunks) > 1
    for c in chunks:
        assert c.section == "Listing"
        body = c.text.split("```python\n")[-1]
        assert all(line.startswith(("value_", "```")) or not line for line in body.split("\n")), c.text[:120]


def test_inline_code_that_looks_like_a_fence_is_not_one():
    text = "# Book — Chapter\n\n## A\n\n```` ```markdown ````\n\n## B\n\n" + para("Body text for B.", 300)
    chunks = chunk_markdown(text, "Book", target=900, max_chars=1000, min_chars=100)
    joined = " ".join(c.text for c in chunks)
    assert "Body text for B." in joined and "\n" not in joined  # no code block was opened
