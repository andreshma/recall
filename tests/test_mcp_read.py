"""MCP passages: best window, readable code, short paths, and recall_books_read (audit 2026-12-07, #8).

The tool returned the first 1,500 characters of ~3,500-character chunks (the
relevant paragraph was often cut), flattened code into one line, showed absolute
Windows paths and gave no way to read further.
"""

import pytest

from recall.mcp_server import McpServer, format_hits, read_passage, short_path


def test_passages_show_the_best_window_with_code_lines_and_a_short_path():
    hit = {
        "book": "B",
        "chapter": "C",
        "path": "C:\\Users\\x\\books\\_md\\python-testing\\04-chapter-3.md",
        "line_start": 10,
        "line_end": 40,
        "cos": 0.8,
        "text": "start of the chunk " * 200,
        "snippet": "def test_two(cards_db):\n    assert cards_db.count() == 0",
    }
    out = format_hits([hit])
    assert "source: python-testing/04-chapter-3.md:10-40 | cos=0.800 | excerpt" in out
    assert "  def test_two(cards_db):\n      assert cards_db.count() == 0" in out
    assert "start of the chunk" not in out and "C:\\Users" not in out


def test_short_path_keeps_book_and_file():
    assert short_path("C:\\a\\b\\_md\\book\\01-ch.md") == "book/01-ch.md"
    assert short_path("/x/_md/book/01-ch.md") == "book/01-ch.md"
    assert short_path(None) == ""


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "_md"
    (root / "book").mkdir(parents=True)
    lines = [f"line {i} " + ("<tag> " if i == 5 else "") + (chr(0x200B) if i == 6 else "") for i in range(1, 101)]
    (root / "book" / "01-ch.md").write_text("\n".join(lines), encoding="utf-8")
    (root / "book" / "notes.txt").write_text("secret", encoding="utf-8")
    (tmp_path / "outside.md").write_text("outside", encoding="utf-8")
    return root


def test_read_returns_the_lines_around_a_passage_sanitized(lib):
    text, a, b = read_passage("book/01-ch.md", 5, 6, context=2, roots=[lib])
    assert (a, b) == (3, 8)
    assert text.splitlines() == ["line 3 ", "line 4 ", "line 5 &lt;tag&gt; ", "line 6 ", "line 7 ", "line 8 "]


@pytest.mark.parametrize(
    "path",
    ["../outside.md", "book/../../outside.md", "/etc/passwd", "C:\\Windows\\win.ini", "book/notes.txt", "x/y/z.md", ""],
)
def test_read_refuses_anything_but_a_library_markdown_file(lib, path):
    with pytest.raises(ValueError):
        read_passage(path, 1, 2, roots=[lib])


def test_read_tool_through_the_server(lib):
    srv = McpServer(lambda *a: [], roots=[lib])
    call = {"name": "recall_books_read", "arguments": {"path": "book/01-ch.md", "line_start": 50, "line_end": 50}}
    r = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call})
    body = r["result"]["content"][0]["text"]
    assert r["result"]["isError"] is False and "book/01-ch.md:30-70" in body and "  line 50 " in body
    bad = {"name": "recall_books_read", "arguments": {"path": "../outside.md", "line_start": 1, "line_end": 1}}
    r = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": bad})
    assert r["result"]["isError"] is True and "outside" not in r["result"]["content"][0]["text"]
