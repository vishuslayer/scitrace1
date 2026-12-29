"""Feature-level drift. Every number reported comes with its method, threshold and sample sizes."""

import math
import re
from collections import Counter
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from scipy.stats import chi2_contingency, ks_2samp

from backend.app.services.tabular import present

TOKEN = re.compile(r"\w+")
EPSILON = 1e-4  # stands in for an empty bin so PSI stays finite
RARE = "(rare or other)"


class Thresholds(BaseModel):
    """A statistic at or above its threshold is significant; at half of it, moderate."""

    model_config = ConfigDict(extra="forbid")
    psi: float = Field(0.2, gt=0, le=10)
    ks: float = Field(0.1, gt=0, le=1)
    ks_alpha: float = Field(0.05, gt=0, lt=1)
    js: float = Field(0.1, gt=0, le=1)  # Jensen-Shannon distance
    chi2_alpha: float = Field(0.01, gt=0, lt=1)
    min_sample: int = Field(100, ge=20)
    missing_points: float = Field(5.0, gt=0, le=100)
    duplicate_points: float = Field(5.0, gt=0, le=100)
    new_category_percent: float = Field(1.0, ge=0, le=100)


def psi(expected: np.ndarray, actual: np.ndarray) -> float:
    e = np.clip(expected / expected.sum(), EPSILON, None)
    a = np.clip(actual / actual.sum(), EPSILON, None)
    return float(np.sum((a - e) * np.log(a / e)))


def js_divergence(p: np.ndarray, q: np.ndarray) -> float:
    """Jensen-Shannon divergence in bits: 0 for identical, 1 for disjoint."""
    p, q = p / p.sum(), q / q.sum()
    m = (p + q) / 2

    def kl(x):
        mask = x > 0
        return float(np.sum(x[mask] * np.log2(x[mask] / m[mask])))

    return max(0.0, min(1.0, (kl(p) + kl(q)) / 2))


def _test(method: str, statistic: float, threshold: float, **extra) -> dict:
    severity = ("significant" if statistic >= threshold
                else "moderate" if statistic >= threshold / 2 else "none")
    return {"method": method, "statistic": round(statistic, 6), "threshold": threshold,
            "severity": severity, **extra}


def numeric_drift(base: np.ndarray, current: np.ndarray, limits: Thresholds) -> tuple[list, dict]:
    distinct = np.unique(base)
    if len(distinct) <= 10:  # discrete: one bin per baseline value, plus "other"
        labels = [f"{v:g}" for v in distinct] + ["other"]

        def count(values):
            found = np.array([(values == v).sum() for v in distinct])
            return np.append(found, len(values) - found.sum())
    else:  # quantile bins from the baseline, fewer for small samples to limit noise
        bins = int(np.clip(min(len(base), len(current)) // 30, 2, 10))
        edges = np.unique(np.quantile(base, np.linspace(0, 1, bins + 1))[1:-1])
        labels = ([f"<= {edges[0]:.4g}"]
                  + [f"{a:.4g} to {b:.4g}" for a, b in zip(edges, edges[1:])]
                  + [f"> {edges[-1]:.4g}"])

        def count(values):
            return np.bincount(np.searchsorted(edges, values, side="left"), minlength=len(edges) + 1)
    expected, actual = count(base), count(current)
    ks = ks_2samp(base, current)
    ks_result = _test("Kolmogorov-Smirnov", float(ks.statistic), limits.ks,
                      p_value=float(ks.pvalue), alpha=limits.ks_alpha)
    if ks.pvalue >= limits.ks_alpha:  # a gap this size is consistent with chance
        ks_result["severity"] = "none"
    tests = [_test("PSI", psi(expected, actual), limits.psi), ks_result]
    return tests, _distribution(labels, expected, actual)


def _distribution(labels, expected, actual) -> dict:
    share = lambda counts: [round(float(c) / max(1, counts.sum()), 6) for c in counts]
    return {"labels": [str(v)[:100] for v in labels],
            "baseline": share(expected), "current": share(actual)}


def categorical_drift(base: Counter, current: Counter, limits: Thresholds,
                      method: str = "Jensen-Shannon distance", top: int | None = None):
    pooled = base + current
    smallest = min(sum(base.values()), sum(current.values()))
    keep = top or int(np.clip(smallest // 20, 2, 30))
    names = [k for k, n in sorted(pooled.items(), key=lambda i: (-i[1], i[0])) if n >= 5][:keep]
    labels = names + ([RARE] if len(names) < len(pooled) else [])

    def align(counts):
        found = [counts[n] for n in names]
        if len(labels) > len(names):
            found.append(sum(counts.values()) - sum(found))
        return np.array(found, dtype=float)

    expected, actual = align(base), align(current)
    table = np.array([expected, actual])
    table = table[:, table.sum(axis=0) > 0]
    p_value = float(chi2_contingency(table).pvalue) if table.shape[1] > 1 else 1.0
    result = _test(method, math.sqrt(js_divergence(expected, actual)), limits.js,
                   p_value=p_value, alpha=limits.chi2_alpha, confirmed_by="chi-square")
    if p_value >= limits.chi2_alpha:  # a gap this size is consistent with chance
        result["severity"] = "none"
    return [result], _distribution(labels, expected, actual)


def category_changes(base: Counter, current: Counter, limits: Thresholds) -> dict:
    def describe(names, counts):
        total = sum(counts.values())
        ordered = sorted(names, key=lambda n: (-counts[n], n))
        return {"count": len(ordered),
                "percent": round(100 * sum(counts[n] for n in ordered) / total, 4) if total else 0.0,
                "examples": [n[:100] for n in ordered[:10]]}

    new = describe(set(current) - set(base), current)
    missing = describe(set(base) - set(current), base)
    notable = any(c["count"] and c["percent"] >= limits.new_category_percent for c in (new, missing))
    return {"new": new, "missing": missing, "notable": notable}


def _timestamp(value: str) -> float:
    moment = datetime.fromisoformat(value)
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


def _family(kind: str) -> str:
    if kind in ("integer", "float"):
        return "numeric"
    return "datetime" if kind == "datetime" else "categorical"


def _column_kind(kind: str, base: pd.Series, current: pd.Series) -> str:
    family = _family(kind)
    if family != "categorical":
        return family
    values = pd.concat([base, current])
    if len(values) == 0:
        return family
    words = values.head(2000).map(lambda v: len(v.split())).mean()
    unique = values.nunique() / len(values)
    if words >= 3 and unique > 0.2:
        return "text"
    # Judged per side, so the same ids appearing in both versions still count as identifiers.
    ids = all(len(side) >= 100 and side.nunique() / len(side) > 0.9 for side in (base, current))
    return "identifier" if ids else "categorical"


def compare_column(name: str, base_type: str, current_type: str,
                   base: pd.Series, current: pd.Series, limits: Thresholds) -> dict:
    base_values, current_values = present(base), present(current)
    feature = {
        "column": name, "baseline_type": base_type, "current_type": current_type,
        "baseline_sample": len(base_values), "current_sample": len(current_values),
        "baseline_missing_percent": round(100 * (1 - len(base_values) / max(1, len(base))), 4),
        "current_missing_percent": round(100 * (1 - len(current_values) / max(1, len(current))), 4),
        "tests": [], "severity": "none", "status": "tested", "note": None,
    }
    if _family(base_type) != _family(current_type):
        return {**feature, "status": "type_changed",
                "note": "Types are not comparable, so distributions were not tested."}
    kind = _column_kind(base_type, base_values, current_values)
    feature["kind"] = kind
    if kind == "identifier":
        return {**feature, "status": "not_tested",
                "note": "Almost every value is unique, like an identifier."}
    enough = min(len(base_values), len(current_values)) >= limits.min_sample

    if kind in ("numeric", "datetime"):
        convert = _timestamp if kind == "datetime" else float
        arrays = []
        for values in (base_values, current_values):
            numbers = np.array([convert(v) for v in values], dtype=float)
            arrays.append(numbers[np.isfinite(numbers)])
        a, b = arrays
        enough = min(len(a), len(b)) >= limits.min_sample
        if len(a) and len(b):
            summary = lambda x: {s: float(getattr(np, s)(x)) for s in ("min", "max", "mean", "median", "std")}
            with np.errstate(over="ignore", invalid="ignore"):
                feature["summary"] = {side: {k: v if math.isfinite(v) else None
                                             for k, v in summary(x).items()}
                                      for side, x in (("baseline", a), ("current", b))}
        if enough:
            feature["tests"], feature["distribution"] = numeric_drift(a, b, limits)
    elif kind == "categorical":
        a, b = Counter(base_values), Counter(current_values)
        if a and b:
            feature["categories"] = category_changes(a, b, limits)
        if enough:
            feature["tests"], feature["distribution"] = categorical_drift(a, b, limits)
    else:
        tokens = [Counter(t for v in values for t in TOKEN.findall(v.lower()))
                  for values in (base_values, current_values)]
        a, b = tokens
        unseen = sum(n for t, n in b.items() if t not in a)
        feature["vocabulary"] = {
            "baseline_size": len(a), "current_size": len(b),
            "jaccard_overlap": round(len(a.keys() & b.keys()) / len(a.keys() | b.keys()), 6) if a or b else 1.0,
            "unseen_token_percent": round(100 * unseen / sum(b.values()), 4) if b else 0.0,
            "top_new_tokens": [t for t, _ in (b - a).most_common(200) if t not in a][:10],
        }
        if enough and a and b:
            lengths = [values.str.len().to_numpy(dtype=float) for values in (base_values, current_values)]
            tests, distribution = numeric_drift(*lengths, limits)
            for test in tests:
                test["method"] += " (text length)"
            token_tests, token_distribution = categorical_drift(
                a, b, limits, "Jensen-Shannon distance (token frequency)",
                top=int(np.clip(min(sum(a.values()), sum(b.values())) // 50, 10, 200)))
            feature["tests"] = tests + token_tests
            feature["distribution"], feature["token_distribution"] = distribution, token_distribution

    if not feature["tests"]:
        feature["status"] = "insufficient_data"
        feature["note"] = f"Each side needs at least {limits.min_sample} usable values."
    else:
        order = ("none", "moderate", "significant")
        feature["severity"] = max((t["severity"] for t in feature["tests"]), key=order.index)
    return feature
