import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import usefulness_report as ur

PYTEST = (
    "[1] Python Testing with pytest: Simple, Rapid, Effective (Okken) — 1 Getting Started — Installing (2022, p. 3)"
    " | python-testing-pytest-2e-okken/02-chapter-1-getting-started.md:10-20 | cos=0.81\ntexto"
)
SECOPS = (
    "[2] Unified SecOps Playbook (Lazaro & Burnap) — 1 Microsoft Defender XDR — Vulnerability (2025)"
    " | unified-secops-playbook-lazaro/02-1-microsoft-defender-xdr.md:5-9 | cos=0.77\ntexto"
)


def injection(ts, *sources):
    body = '<recall_books source="local index of technical books">\nPassages...\n' + "\n".join(sources)
    return {
        "type": "attachment",
        "timestamp": ts,
        "attachment": {
            "type": "hook_additional_context",
            "hookEvent": "UserPromptSubmit",
            "hookName": "UserPromptSubmit",
            "content": [body + "\n</recall_books>"],
        },
    }


def prompt(ts, text="pregunta"):
    return {"type": "user", "timestamp": ts, "promptId": "p", "message": {"role": "user", "content": text}}


def tool_result(ts):
    return {
        "type": "user",
        "timestamp": ts,
        "promptId": "p",
        "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]},
    }


def say(ts, text=None, tool=None):
    blocks = []
    if text is not None:
        blocks.append({"type": "text", "text": text})
    if tool is not None:
        blocks.append({"type": "tool_use", "name": tool, "input": {}})
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": blocks}}


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\nbasura\n", encoding="utf-8")


def test_parse_sources_reads_title_authors_and_book_slug():
    src = ur.parse_sources("intro\n" + PYTEST + "\n" + SECOPS)
    assert [s["book"] for s in src] == ["python-testing-pytest-2e-okken", "unified-secops-playbook-lazaro"]
    assert src[0]["title"] == "Python Testing with pytest"
    assert src[0]["authors"] == "Okken"
    assert src[1]["title"] == "Unified SecOps Playbook" and src[1]["authors"] == "Lazaro & Burnap"


def test_parse_sources_accepts_windows_separators():
    line = PYTEST.replace("python-testing-pytest-2e-okken/", "python-testing-pytest-2e-okken\\")
    assert ur.parse_sources(line)[0]["book"] == "python-testing-pytest-2e-okken"


def test_cited_matches_title_authors_or_slug_case_insensitively():
    s = ur.parse_sources(SECOPS)[0]
    assert ur.cited(s, "Según el *unified secops playbook*, cap. 1")
    assert ur.cited(s, "como dicen Lazaro & Burnap")
    assert ur.cited(s, "ver unified-secops-playbook-lazaro/02")
    assert not ur.cited(s, "Defender XDR prioriza vulnerabilidades")


def test_turn_outcomes_cited_searched_and_ignored(tmp_path):
    rows = [
        # Turn 1: cites the injected book after a tool round trip.
        prompt("2026-12-22T10:00:00Z"),
        injection("2026-12-22T10:00:01Z", PYTEST),
        say("2026-12-22T10:00:02Z", tool="Bash"),
        tool_result("2026-12-22T10:00:03Z"),
        say("2026-12-22T10:00:04Z", "Como explica Python Testing with pytest, cap. 1..."),
        # Turn 2: does not cite, but searches the books.
        prompt("2026-12-22T11:00:00Z"),
        injection("2026-12-22T11:00:01Z", SECOPS),
        say("2026-12-22T11:00:02Z", tool="mcp__recall__recall_books_search"),
        tool_result("2026-12-22T11:00:03Z"),
        say("2026-12-22T11:00:04Z", "Respuesta sin cita"),
        # Turn 3: ignores the injection.
        prompt("2026-12-22T12:00:00Z"),
        injection("2026-12-22T12:00:01Z", SECOPS),
        say("2026-12-22T12:00:02Z", "otra cosa"),
        # Turn 4: no injection, proactive search (the design rule).
        prompt("2026-12-22T13:00:00Z"),
        say("2026-12-22T13:00:01Z", tool="mcp__recall__recall_books_search"),
    ]
    write(tmp_path / "proj" / "s.jsonl", rows)
    turns = ur.scan(tmp_path)
    assert [t["outcome"] for t in turns if t["sources"]] == ["cited", "searched", "ignored"]
    s = ur.summarize(turns)
    assert s["injections"] == 3 and s["cited"] == 1 and s["searched"] == 1 and s["ignored"] == 1
    assert s["proactive_searches"] == 1
    assert s["by_book"]["unified-secops-playbook-lazaro"] == {"cited": 0, "searched": 1, "ignored": 1}


def test_a_later_prompt_closes_the_turn(tmp_path):
    # A citation in the answer to the *next* prompt does not count for this injection.
    rows = [
        prompt("2026-12-22T10:00:00Z"),
        injection("2026-12-22T10:00:01Z", PYTEST),
        say("2026-12-22T10:00:02Z", "nada"),
        prompt("2026-12-22T10:05:00Z"),
        say("2026-12-22T10:05:01Z", "Python Testing with pytest"),
    ]
    write(tmp_path / "p" / "s.jsonl", rows)
    assert [t["outcome"] for t in ur.scan(tmp_path) if t["sources"]] == ["ignored"]


def test_since_filters_by_turn_start_and_subagent_files_are_skipped(tmp_path):
    rows = [prompt("2026-12-01T10:00:00Z"), injection("2026-12-01T10:00:01Z", PYTEST), say("2026-12-01T10:00:02Z", "x")]
    write(tmp_path / "p" / "old.jsonl", rows)
    write(tmp_path / "p" / "s" / "subagents" / "agent-1.jsonl", [prompt("2026-12-22T10:00:00Z"), *rows[1:]])
    assert ur.scan(tmp_path, since="2026-12-14") == []
    assert len([t for t in ur.scan(tmp_path) if t["sources"]]) == 1


def test_summary_rate_is_none_without_injections():
    assert ur.summarize([])["useful_rate"] is None


# Several roots (2026-12-28: the Windows-only run saw 43 turns while WSL had
# 711, so the first conclusion about the rule was drawn from 6 % of the work).
def test_several_roots_are_added_up_and_reported_per_root(tmp_path, capsys):
    win, wsl = tmp_path / "win", tmp_path / "wsl"
    write(
        win / "p" / "a.jsonl",
        [
            prompt("2026-12-24T10:00:00Z"),
            injection("2026-12-24T10:00:01Z", PYTEST),
            say("2026-12-24T10:00:02Z", "según Python Testing with pytest"),
        ],
    )
    write(
        wsl / "q" / "b.jsonl",
        [
            prompt("2026-12-24T11:00:00Z"),
            say("2026-12-24T11:00:01Z", tool="mcp__recall__recall_books_search"),
            prompt("2026-12-24T11:01:00Z"),
            say("2026-12-24T11:01:01Z", "x"),
        ],
    )
    assert ur.main(["--root", str(win), "--root", str(wsl), "--json"]) == 0
    s = json.loads(capsys.readouterr().out)
    assert (s["turns"], s["injections"], s["cited"], s["proactive_searches"]) == (3, 1, 1, 1)
    assert s["by_root"] == {
        str(win): {"turns": 1, "injections": 1, "proactive_searches": 0},
        str(wsl): {"turns": 2, "injections": 0, "proactive_searches": 1},
    }


def test_a_missing_root_fails_instead_of_counting_zero(tmp_path, capsys):
    write(tmp_path / "ok" / "p" / "a.jsonl", [prompt("2026-12-24T10:00:00Z"), say("2026-12-24T10:00:01Z", "x")])
    assert ur.main(["--root", str(tmp_path / "ok"), "--root", str(tmp_path / "nope")]) == 1
    assert "nope" in capsys.readouterr().err
