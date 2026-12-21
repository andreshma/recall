"""Threshold calibration of ``recall eval``: it must score prompts as the hook does."""

from __future__ import annotations

import pytest

from recall.evaluation import NEGATIVE_PROMPTS, POSITIVE_PROMPTS, evaluate

# A negative prompt the hook's filters let through (it searches it).
NEG = "escribe un script de PowerShell que liste los archivos más grandes"
QUERY = {
    "id": "T1",
    "type": "book",
    "qlang": "es",
    "dlang": "en",
    "q": "cono de incertidumbre",
    "rel": {"path": [r"libro[\\/]01\.md"]},
}


def hit(cos: float, hub: float | None = 0.0, path: str = "C:\\_md\\libro\\01.md") -> dict:
    h = {"cos": cos, "path": path, "book_id": "libro"}
    if hub is not None:
        h["hub"] = hub
    return h


class FakeSearcher:
    """Fixed hits per prompt; ``hub_ready`` as the in-process searcher reports it."""

    def __init__(self, hits: dict[str, list[dict]], default: list[dict], hub_ready: bool = True):
        self.hits, self.default, self.hub_ready, self.ks = hits, default, hub_ready, []

    def search(self, q, k=5):
        self.ks.append(k)
        return [dict(h) for h in self.hits.get(q, self.default)][:k]


def run(hits, default=None, hub_weight=1.0, hub_ready=True):
    s = FakeSearcher(hits, default or [hit(0.80, 0.0)], hub_ready)
    return evaluate(s, [QUERY], hub_weight=hub_weight), s


def test_negative_is_scored_with_the_hub_prior_like_the_hook():
    # 2026-12-21: raw cosine 0.775 >= threshold 0.76, but the hook compared
    # 0.775 - 0.02 = 0.755 and did not inject; eval reported a false alarm.
    res, _ = run({NEG: [hit(0.775, 0.02)], **{p: [hit(0.60)] for p in NEGATIVE_PROMPTS if p != NEG}})
    c = res["calibration"]
    assert c["score"] == "cos - hub"
    assert c["neg_max"] == pytest.approx(0.755)
    assert c["neg_max_cos"] == pytest.approx(0.775)
    assert c["neg_max"] < 0.76


def test_score_is_the_best_of_the_hits_the_hook_sees():
    # The hook injects if ANY of its 8 hits clears the threshold, not only the first.
    hits = [hit(0.70, 0.0, "a.md")] * 7 + [hit(0.74, -0.03, "b.md"), hit(0.99, -0.5, "ninth.md")]
    res, s = run({NEG: hits, **{p: [hit(0.60)] for p in NEGATIVE_PROMPTS if p != NEG}})
    assert res["calibration"]["neg_max"] == pytest.approx(0.77)  # 8th hit; the 9th is out of reach
    assert all(k >= 8 for k in s.ks)


def test_positives_use_the_same_score():
    res, _ = run({}, default=[hit(0.80, 0.05)])
    c = res["calibration"]
    assert c["pos_min"] == pytest.approx(0.75)
    assert c["pos_min_cos"] == pytest.approx(0.80)
    assert len(c["pos"]) == 1 + len(POSITIVE_PROMPTS) - len(c["pos_skipped"])


def test_without_hub_prior_it_says_it_compares_raw_cosines():
    res, _ = run({NEG: [hit(0.775, None)]}, default=[hit(0.70, None)], hub_ready=False)
    c = res["calibration"]
    assert c["score"] == "cos"
    assert c["neg_max"] == pytest.approx(0.775)


def test_weight_zero_keeps_raw_cosines_for_the_experiments():
    res, _ = run({NEG: [hit(0.775, 0.02)]}, default=[hit(0.70, 0.02)], hub_weight=0.0)
    assert res["calibration"]["score"] == "cos"
    assert res["calibration"]["neg_max"] == pytest.approx(0.775)
