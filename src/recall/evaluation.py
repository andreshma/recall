"""Retrieval regression over the hand-labeled book queries.

Metrics per group (TOTAL, EN->EN, ES->EN cross-language): R@5 (at least one relevant chunk in the top 5) and
MRR@10. Relevance is by path: the chunk's path matches some regex in
``rel.path``.

It also calibrates the hook threshold: the score of queries that SHOULD
inject (regression set + realistic prompts) versus prompts that should NOT
(commands, chit-chat, mechanical tasks), after applying the same
trivial/mechanical filters as the hook. Negatives the filter already skips do
not count toward the threshold, and a positive the filter would skip is a
filter bug.

The score is the one the hook compares with its threshold: the best
``cos - hub_weight * hub`` (ADR 0011) among the ``HOOK_K`` hits it asks for.
Without the hub prior (``hub_weight`` 0, or a searcher whose prior is not
loaded) it is the best raw cosine, and ``calibration["score"]`` says which.
"""

from __future__ import annotations

import functools
import json
import re
import time
from pathlib import Path

# Hits the hook asks the service for (recall_hook.search); its threshold sees only these.
HOOK_K = 8

NEGATIVE_PROMPTS = [
    "arregla el typo en la línea 12 del README",
    "corre los tests y dime qué falla",
    "hola, ¿cómo estás?",
    "haz commit de los cambios con un mensaje claro",
    "renombra la variable foo a bar en utils.py",
    "what time is it in Mexico City",
    "resume este correo para mi equipo",
    "sube la versión a 0.12.0 en el CHANGELOG",
    "ordena alfabéticamente esta lista",
    "explícame este error de PowerShell: Access is denied",
    "borra la rama vieja y haz push",
    "abre el archivo de configuración y cambia el puerto a 8080",
    "gracias, eso era todo por hoy",
    "can you format this JSON nicely",
    "agrega un endpoint GET /users al controlador de FastAPI",
    "por qué falla este test de pytest con KeyError en la línea 40",
    "actualiza las dependencias del package.json a la última versión",
    "revisa este PR y dime si hay algo raro",
    "escribe un script de PowerShell que liste los archivos más grandes",
    "pon el título del README en negritas",
    "crea un archivo .gitignore para un proyecto de Python",
    "dame el diff del último commit",
    "cuánto espacio libre queda en el disco C",
    "mueve estos archivos a la carpeta docs",
    "traduce este párrafo al inglés",
    "can you fix the failing build",
    "add a docstring to this function",
    "lee el archivo config.yaml y dime qué puerto usa",
]

# Realistic prompts (full sentences, as the user writes them) that SHOULD inject.
POSITIVE_PROMPTS = [
    "explícame el cono de incertidumbre para estimar este proyecto",
    "¿cómo diseño las alertas por tasa de consumo del presupuesto de errores?",
    "qué patrón uso para publicar eventos de forma confiable desde una transacción",
    "cómo partir el monolito en microservicios sin big bang",
    "¿conviene usar sagas o transacciones distribuidas para este flujo de pedidos?",
    "how should I model aggregates and their boundaries",
    "qué diferencia hay entre mocks y stubs y cuándo usar cada uno",
    "cómo hago threat modeling de esta API con STRIDE",
    "recomiéndame una estrategia de versionado para la API REST",
    "cómo gestiono el estado remoto de terraform en equipo",
]


@functools.cache
def _hook():
    """``recall_hook.py`` (outside the package): its filters and scoring are the reference."""
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "recall_hook.py"
    spec = importlib.util.spec_from_file_location("recall_hook", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"could not load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _hook_filters():
    """The hook's trivial/mechanical filters."""
    mod = _hook()
    return lambda p: mod.is_trivial(p, mod.DEFAULT_HOOK["min_prompt_chars"]) or mod.is_mechanical(p)


def hook_weight(cfg: dict) -> float:
    """``hub_weight`` of the hook config as the hook reads it (invalid or negative: 0)."""
    return _hook().hub_weight_of(cfg.get("hook", {}))


def install_hub(searcher, cfg: dict, cache_dir: Path | None) -> bool:
    """Give an in-process searcher the hub prior the service computes (ADR 0011).

    Uses the same reference cache as the service (``hub_ref.npz`` in
    ``cache_dir``), so it is cheap after the service has started once. False
    when the prior is off in the config.
    """
    if not cfg.get("search", {}).get("hub_prior", True) or not hasattr(searcher, "set_hub_reference"):
        return False
    from . import hub

    searcher.set_hub_reference(hub.reference(searcher.emb, searcher.cfg, cache_dir))
    return bool(searcher.hub_ready)


def hook_score(hits: list[dict], hub_weight: float) -> float:
    """What the hook compares with its threshold: the best adjusted score of its hits."""
    adjusted = _hook().adjusted
    vals = [a for a in (adjusted(h, hub_weight) for h in hits[:HOOK_K]) if a is not None]
    return max(vals, default=0.0)


def load_queries(path: Path) -> list[dict]:
    """Queries of type ``libro`` (book)."""
    with open(path, encoding="utf-8") as f:
        return [q for q in json.load(f) if q.get("type") == "book"]


def is_relevant(q: dict, hit: dict) -> bool:
    """The hit's path matches some regex in ``q['rel']['path']``."""
    p = (hit.get("path") or "").replace("/", "\\")
    return any(re.search(rx, p, re.I) for rx in q["rel"].get("path", []))


def _rank_scores(q: dict, hits: list[dict]) -> tuple[float, int]:
    """(reciprocal rank@10, hit in top 5) of the first relevant hit."""
    for i, h in enumerate(hits[:10]):
        if is_relevant(q, h):
            return 1.0 / (i + 1), int(i < 5)
    return 0.0, 0


def _agg(rows: list[dict], sel) -> dict | None:
    s = [r for r in rows if sel(r)]
    if not s:
        return None
    return {"n": len(s), "r5": sum(r["r5"] for r in s) / len(s), "mrr": sum(r["rr"] for r in s) / len(s)}


def _probe(searcher, prompts, skipped, hub_weight: float) -> list[dict]:
    """Hook score and best cosine of each prompt, and whether the hook's filters skip it."""
    out = []
    for p in prompts:
        hits = searcher.search(p, k=HOOK_K)
        out.append(
            {
                "prompt": p,
                "score": hook_score(hits, hub_weight),
                "best_cos": hook_score(hits, 0.0),
                "skipped": skipped(p),
            }
        )
    return out


def evaluate(searcher, queries: list[dict], k: int = 10, hub_weight: float = 0.0) -> dict:
    """R@5 and MRR@10 per group, latencies and threshold calibration.

    ``hub_weight`` > 0 scores the calibration as the hook does when the
    searcher has its hub prior (:func:`install_hub`); 0 (the default, used by
    the model experiments) compares raw cosines.
    """
    w = hub_weight if hub_weight > 0 and getattr(searcher, "hub_ready", False) else 0.0
    rows, lat = [], []
    for q in queries:
        t = time.perf_counter()
        hits = searcher.search(q["q"], k=max(k, HOOK_K))
        lat.append(time.perf_counter() - t)
        rr, r5 = _rank_scores(q, hits)
        rows.append(
            {
                "id": q["id"],
                "qlang": q["qlang"],
                "dlang": q["dlang"],
                "r5": r5,
                "rr": rr,
                "best_cos": hits[0]["cos"] if hits else 0.0,
                "score": hook_score(hits, w),
                "cos": hook_score(hits, 0.0),
                "top": [f"{h['book_id']}/{Path(h['path']).name}" for h in hits[:3]],
            }
        )

    skipped = _hook_filters()
    neg = _probe(searcher, NEGATIVE_PROMPTS, skipped, w)
    real = _probe(searcher, POSITIVE_PROMPTS, skipped, w)
    pos_real = [r for r in real if not r["skipped"]]
    neg_kept = [n for n in neg if not n["skipped"]]
    pos = sorted([r["score"] for r in rows] + [r["score"] for r in pos_real])
    neg_s = sorted(n["score"] for n in neg_kept)
    pos_cos = min([r["cos"] for r in rows] + [r["best_cos"] for r in pos_real])
    neg_cos = max(n["best_cos"] for n in neg_kept)
    lat.sort()
    return {
        "groups": {
            "TOTAL": _agg(rows, lambda r: True),
            "EN->EN": _agg(rows, lambda r: r["qlang"] == "en"),
            "ES->EN (cross)": _agg(rows, lambda r: r["qlang"] == "es" and r["dlang"] == "en"),
        },
        "latency_s": {"p50": lat[len(lat) // 2], "max": lat[-1]},
        "calibration": {
            "score": "cos - hub" if w else "cos",
            "hub_weight": w,
            "pos_min": pos[0],
            "neg_max": neg_s[-1],
            "pos": pos,
            "neg": neg_s,
            "pos_min_cos": pos_cos,
            "neg_max_cos": neg_cos,
            "neg_detail": neg,
            "pos_real": real,
            "pos_skipped": [r["prompt"] for r in real if r["skipped"]],
        },
        "rows": rows,
    }
