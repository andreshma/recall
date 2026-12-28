"""CLI: ``recall index | check | search | serve | mcp | status | eval``."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import config

#: Labeled query set of a source checkout; a wheel install has no tests/ tree.
DEFAULT_QUERIES = Path(__file__).resolve().parents[2] / "tests" / "data" / "queries_books.json"


def _utf8_stdio() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


def cmd_index(a) -> int:
    """Index (incremental by default)."""
    from .embedder import from_config
    from .indexer import Indexer

    cfg = config.load()
    colls = cfg["collections"]
    if a.root:
        colls = {"books": {"roots": a.root}}
    if a.dml_device is not None:
        cfg["model"]["index_providers"] = [f"DmlExecutionProvider:{a.dml_device}", "CPUExecutionProvider"]
    if a.cpu:
        cfg["model"]["index_providers"] = ["CPUExecutionProvider"]
    config.ensure_home()
    issues = _library_issues(cfg, colls, only_new=not (a.rebuild or a.rechunk))
    blocked = sorted({i.book_id for i in issues if i.severity == "error"})
    if blocked and not a.allow_small:
        print(
            f"recall index: not indexing; {len(blocked)} book(s) look like failed conversions: "
            f"{', '.join(blocked)}. Fix them or pass --allow-small.",
            file=sys.stderr,
        )
        return 2
    if a.rebuild or a.rechunk:
        backup = backup_index(config.db_path())
        if backup:
            print(f"recall index: backup of the previous index at {backup}", file=sys.stderr)
    emb = from_config(cfg, "index")
    provs = getattr(emb, "providers", None)  # the Embedder protocol does not require it
    print(f"recall index: providers {provs}, db {config.db_path()}", file=sys.stderr)
    rep = Indexer(config.db_path(), emb, chunking=cfg.get("chunking")).run(
        colls, rebuild=a.rebuild, rechunk=a.rechunk, limit_files=a.limit_files
    )
    print(json.dumps(asdict(rep), ensure_ascii=False, indent=1))
    return 1 if rep.errors else 0


#: Dated index backups kept next to the index (older ones are deleted).
KEEP_BACKUPS = 2


def backup_index(db: Path) -> Path | None:
    """Copy ``db`` to ``index.sqlite3.bak-YYYYMMDD-HHMMSS`` before a rebuild or re-chunk.

    ``--rebuild`` deletes every chunk in place: a failure halfway (out of memory,
    a crash) left hours of GPU work and the calibration evidence of ADR 0011 gone.
    The copy uses SQLite's backup API, so it is consistent even while the
    service reads the index. Returns the path, or None if there is no index.
    """
    import sqlite3
    import time

    if not db.is_file():
        return None
    dst = db.with_name(f"{db.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    src = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        out = sqlite3.connect(dst)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    old = sorted(db.parent.glob(f"{db.name}.bak-*"))[:-KEEP_BACKUPS]
    for p in old:
        try:
            p.unlink()
        except OSError:
            continue  # an old copy still open or locked: pruned on the next backup
    return dst


def _indexed_books(db: Path) -> set[str]:
    """Book ids already in the index (empty if there is none yet)."""
    if not db.exists():
        return set()
    from . import store

    try:
        con = store.open_ro(db)
        try:
            return {r[0] for r in con.execute("select distinct book_id from files")}
        finally:
            con.close()
    except Exception:  # an unreadable index is reported by the indexer itself
        return set()


def _library_issues(cfg: dict, colls: dict, only_new: bool) -> list:
    """Run the library quality gate (``recall.library_check``) and print what it finds."""
    from . import library_check, metadata
    from .indexer import discover

    found, _ = discover(colls)
    roots = [r for c in colls.values() for r in (c.get("roots") or [])]
    dirs = library_check.book_dirs(roots)
    books = None
    if only_new:
        books = (dirs | {sf.book_id for sf in found.values()}) - _indexed_books(config.db_path())
    issues = library_check.check(found, metadata.load(cfg.get("metadata_file")), books=books, dirs=dirs)
    if issues:
        print(library_check.format_issues(issues), file=sys.stderr)
    return issues


def cmd_check(a) -> int:
    """Check the whole library (sizes, metadata, invisible characters); exit 1 on errors."""
    cfg = config.load()
    issues = _library_issues(cfg, cfg["collections"], only_new=False)
    errors = sum(i.severity == "error" for i in issues)
    print(json.dumps({"errors": errors, "warnings": len(issues) - errors}))
    return 1 if errors else 0


def _searcher(cfg):
    from .search import make_searcher

    return make_searcher(cfg)


def cmd_search(a) -> int:
    """Search and print results (via the service if alive; otherwise in-process)."""
    from . import client

    try:
        hits = client.search(a.query, k=a.k)
    except client.ServiceUnavailable:
        hits = _searcher(config.load()).search(a.query, k=a.k)
    for i, h in enumerate(hits, 1):
        print(f"[{i}] cos={h['cos']:.3f} {h['book']} — {h['chapter']} — {h['section']}")
        print(f"    {h['path']}:{h['line_start']}-{h['line_end']} via={','.join(h['via'])}")
        if a.text:
            print("    " + h["text"][:400].replace("\n", " "))
    return 0


def cmd_serve(a) -> int:
    """Local HTTP service (blocks)."""
    from .service import serve

    return serve()


def cmd_mcp(a) -> int:
    """Stdio MCP server."""
    from .mcp_server import run_stdio

    return run_stdio()


def cmd_status(a) -> int:
    """Index and service status."""
    from . import client, store

    out: dict = {"home": str(config.home()), "db": str(config.db_path())}
    p = config.db_path()
    if p.is_file():
        con = store.open_ro(p)
        out["chunks"] = con.execute("select count(*) from chunks").fetchone()[0]
        out["files"] = con.execute("select count(*) from files").fetchone()[0]
        out["books"] = con.execute("select count(distinct book_id) from files").fetchone()[0]
        out["generation"] = store.generation(con)
        ident = store.get_meta(con, "model_identity")
        out["model"] = json.loads(ident) if ident else None
        con.close()
    try:
        out["service"] = client.health()
    except client.ServiceUnavailable as e:
        out["service"] = f"unavailable ({e})"
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def cmd_eval(a) -> int:
    """Regression over the book queries."""
    from .evaluation import evaluate, hook_weight, install_hub, load_queries

    queries = Path(a.queries) if a.queries else DEFAULT_QUERIES
    if not queries.is_file():
        # The labeled sets live in the source checkout (tests/data), not in the wheel.
        print(f"recall eval: query set not found: {queries}; pass --queries FILE", file=sys.stderr)
        return 2
    cfg = config.load()
    searcher = _searcher(cfg)
    weight = hook_weight(cfg)
    if weight:
        # The hook's threshold applies to cos - hub_weight * hub (ADR 0011):
        # calibrating against raw cosines reported false alarms.
        try:
            if not install_hub(searcher, cfg, config.home()):
                weight = 0.0
        except Exception as e:
            print(
                f"recall eval: hub prior unavailable ({type(e).__name__}: {e}); comparing raw cosines", file=sys.stderr
            )
            weight = 0.0
    res = evaluate(searcher, load_queries(queries), hub_weight=weight)
    for g, v in res["groups"].items():
        if v is None:  # group with no queries in this set
            print(f"{g:16s} n= 0")
            continue
        print(f"{g:16s} n={v['n']:2d} R@5={v['r5']:.2f} MRR={v['mrr']:.2f}")
    c = res["calibration"]
    print(f"latency p50={res['latency_s']['p50']:.3f}s max={res['latency_s']['max']:.3f}s")
    thr = float(cfg.get("hook", {}).get("threshold", 0.0))
    print(
        f"threshold {thr:.2f} vs {c['score']}: positives min={c['pos_min']:.3f}  negatives max={c['neg_max']:.3f}"
        f"  (raw cos: {c['pos_min_cos']:.3f} / {c['neg_max_cos']:.3f})"
    )
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    _utf8_stdio()
    ap = argparse.ArgumentParser(prog="recall", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("index", help="index the books (incremental)")
    p.add_argument("--rebuild", action="store_true", help="delete the index and rebuild it")
    p.add_argument(
        "--rechunk",
        action="store_true",
        help="re-chunk every file (after a chunking change); unchanged chunks keep their vectors",
    )
    p.add_argument("--root", action="append", help="books root (repeatable, in precedence order)")
    p.add_argument("--limit-files", type=int, help="process at most N new/changed files")
    p.add_argument("--dml-device", type=int, help="DirectML adapter (0, 1...) used for embedding")
    p.add_argument("--cpu", action="store_true", help="embed on CPU only")
    p.add_argument(
        "--allow-small",
        action="store_true",
        help="index books that the quality gate flags as too small (a real short book)",
    )
    p.set_defaults(fn=cmd_index)
    sub.add_parser("check", help="check the library (book sizes, metadata, invisible characters)").set_defaults(
        fn=cmd_check
    )
    p = sub.add_parser("search", help="search the index")
    p.add_argument("query", nargs="+", help="one or more phrasings of the query (ES and EN)")
    p.add_argument("-k", type=int, default=5, help="number of results (default 5)")
    p.add_argument("--text", action="store_true", help="also print the start of each fragment")
    p.set_defaults(fn=cmd_search)
    sub.add_parser("serve", help="local search service (blocks)").set_defaults(fn=cmd_serve)
    sub.add_parser("mcp", help="MCP server over stdio").set_defaults(fn=cmd_mcp)
    sub.add_parser("status", help="index and service status").set_defaults(fn=cmd_status)
    p = sub.add_parser("eval", help="R@5/MRR regression over labeled queries")
    p.add_argument("--queries", help="labeled query set (default: tests/data/queries_books.json of the checkout)")
    p.add_argument("--out", help="write the full result as JSON to this file")
    p.set_defaults(fn=cmd_eval)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
