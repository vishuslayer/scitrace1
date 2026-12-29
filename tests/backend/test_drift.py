"""Synthetic data with known changes."""

from collections import Counter
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from backend.app.services.comparison import build_report
from backend.app.services.drift import Thresholds, _test, compare_column, js_divergence, psi

LIMITS = Thresholds()


def series(values):
    return pd.Series([str(v) for v in values], dtype=object)


def column(base, current, kind="float", current_kind=None, limits=LIMITS):
    return compare_column("x", kind, current_kind or kind, series(base), series(current), limits)


def normal(mean, n, seed):
    return np.random.default_rng(seed).normal(mean, 1, n).round(4)


def choice(weights, n, seed):
    return np.random.default_rng(seed).choice(list("abc"), n, p=weights)


def test_statistics_match_hand_calculations():
    assert psi(np.array([50, 50]), np.array([80, 20])) == pytest.approx(0.3 * np.log(1.6) - 0.3 * np.log(0.4))
    assert js_divergence(np.array([1, 0]), np.array([0, 1])) == 1
    assert js_divergence(np.array([3, 1]), np.array([3, 1])) == 0


def test_threshold_boundaries():
    assert _test("m", 0.2, 0.2)["severity"] == "significant"
    assert _test("m", 0.19999, 0.2)["severity"] == "moderate"
    assert _test("m", 0.1, 0.2)["severity"] == "moderate"
    assert _test("m", 0.09999, 0.2)["severity"] == "none"


@pytest.mark.parametrize("n", [100, 200, 2000])
def test_same_distribution_is_rarely_flagged(n):
    """A false-alarm check over many independent samples, not a single lucky seed."""
    numeric = sum(column(normal(0, n, s), normal(0, n, s + 1000))["severity"] == "significant"
                  for s in range(100))
    categorical = sum(column(choice([.5, .3, .2], n, s), choice([.5, .3, .2], n, s + 1000),
                             "string")["severity"] == "significant" for s in range(100))
    # Small samples are noisy; at 100 rows up to about one in five is tolerated.
    assert numeric <= (20 if n == 100 else 10) and categorical <= 2


@pytest.mark.parametrize("n", [100, 500])
def test_moderate_categorical_shift_is_usually_detected(n):
    hits = sum(column(choice([.5, .3, .2], n, s), choice([.3, .3, .4], n, s + 1000),
                      "string")["severity"] == "significant" for s in range(100))
    assert hits >= (60 if n == 100 else 98)


def test_same_text_distribution_is_rarely_flagged():
    words = [f"w{i}" for i in range(2000)]
    weights = 1 / np.arange(1, 2001)

    def messages(seed, n):
        rng = np.random.default_rng(seed)
        return [" ".join(rng.choice(words, 10, p=weights / weights.sum())) for _ in range(n)]

    for n in (100, 1000):
        hits = sum(column(messages(s, n), messages(s + 1000, n), "string")["severity"] == "significant"
                   for s in range(20))
        assert hits <= 4, (n, hits)


def test_numeric_shift():
    result = column(normal(0, 500, 1), normal(1, 500, 2))
    assert result["severity"] == "significant"
    assert {t["method"] for t in result["tests"]} == {"PSI", "Kolmogorov-Smirnov"}
    assert all(t["severity"] == "significant" and t["threshold"] for t in result["tests"])
    assert result["summary"]["current"]["mean"] == pytest.approx(1, abs=0.15)
    assert sum(result["distribution"]["current"]) == pytest.approx(1, abs=1e-4)


def test_discrete_and_constant_numbers():
    assert column([0, 1] * 100, [0, 1] * 100, "integer")["severity"] == "none"
    assert column([5] * 200, [6] * 200, "integer")["severity"] == "significant"


def test_categorical_shift_new_and_missing():
    result = column(["a", "b"] * 200, ["a"] * 200 + ["z"] * 200, "string")
    assert result["severity"] == "significant"
    assert result["categories"]["new"] == {"count": 1, "percent": 50.0, "examples": ["z"]}
    assert result["categories"]["missing"]["examples"] == ["b"]


def test_rare_new_category_is_listed_but_not_notable():
    result = column(["a", "b"] * 500, ["a", "b"] * 500 + ["q"], "string")
    assert result["categories"]["new"]["count"] == 1 and not result["categories"]["notable"]
    assert result["severity"] == "none"


def test_text_vocabulary_change():
    base = [f"see you at the park number {i}" for i in range(200)]
    spam = [f"win a free cash prize now claim your reward today {i}" for i in range(200)]
    result = column(base, spam, "string")
    assert result["kind"] == "text" and result["severity"] == "significant"
    assert result["vocabulary"]["unseen_token_percent"] > 80
    assert "cash" in result["vocabulary"]["top_new_tokens"]
    assert column(base, base, "string")["severity"] == "none"


def test_small_samples_types_and_identifiers():
    assert column([1] * 99, [2] * 99)["status"] == "insufficient_data"
    assert column([1] * 100, [1] * 100)["status"] == "tested"
    assert column([], [1], "float")["status"] == "insufficient_data"
    assert column(["1"], ["a"], "integer", "string")["status"] == "type_changed"
    ids = [f"id-{i}" for i in range(200)]
    assert column(ids, ids, "string")["status"] == "not_tested"


def test_datetime_shift():
    base = [f"2026-01-{d:02d}" for d in range(1, 29)] * 8
    later = [f"2026-06-{d:02d}" for d in range(1, 29)] * 8
    assert column(base, later, "datetime")["severity"] == "significant"


def test_invalid_thresholds():
    for bad in ({"psi": 0}, {"js": 2}, {"min_sample": 1}, {"unknown": 1}):
        with pytest.raises(ValidationError):
            Thresholds(**bad)


def version(number, **types):
    return SimpleNamespace(id=f"v{number}", number=number, processed_artifact=None,
                           schema=[{"name": n, "type": t} for n, t in types.items()])


def report(base, new, base_types, new_types, rules=()):
    return build_report(version(1, **base_types), version(2, **new_types),
                        pd.DataFrame(base), pd.DataFrame(new), list(rules), LIMITS)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


def test_identical_data_reports_no_change():
    data = {"g": ["a", "b"] * 100}
    result = report(data, data, {"g": "string"}, {"g": "string"})
    assert kinds(result) == ["no_significant_change"] and result["recommendations"] == []


def test_schema_and_quality_changes():
    base = {"g": ["a", "b"] * 100, "gone": ["1"] * 200}
    new = {"g": ["a", "b"] * 80 + [""] * 40, "extra": ["1"] * 200}
    rule = {"name": "filled", "type": "max_missing", "column": "g", "max_percent": 0}
    result = report(base, new, {"g": "string", "gone": "integer"},
                    {"g": "string", "extra": "integer"}, [rule])
    assert result["schema_changes"]["added"] == ["extra"]
    assert result["schema_changes"]["removed"] == ["gone"]
    assert kinds(result) == ["schema_change", "quality_degradation"]
    assert result["quality"]["missing_increased"] == ["g"]
    assert result["quality"]["newly_failed_rules"][0]["rule"] == "filled"
