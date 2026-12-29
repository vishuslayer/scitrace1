"""Compare two loaded versions and classify what changed."""

import pandas as pd

from backend.app.services.drift import Thresholds, compare_column
from backend.app.services.quality import evaluate


def _side(version, frame: pd.DataFrame) -> dict:
    duplicates = int(frame.duplicated().sum())
    return {"version_id": version.id, "number": version.number, "row_count": len(frame),
            "column_count": len(frame.columns), "duplicate_rows": duplicates,
            "duplicate_percent": round(100 * duplicates / len(frame), 4) if len(frame) else 0.0}


def build_report(baseline, current, base: pd.DataFrame, new: pd.DataFrame,
                 rules: list, limits: Thresholds) -> dict:
    base_types = {c["name"]: c["type"] for c in baseline.schema}
    new_types = {c["name"]: c["type"] for c in current.schema}
    schema = {
        "added": [c for c in new_types if c not in base_types],
        "removed": [c for c in base_types if c not in new_types],
        "type_changed": [{"column": c, "from": base_types[c], "to": new_types[c]}
                         for c in base_types if c in new_types and base_types[c] != new_types[c]],
    }
    features = [compare_column(c, base_types[c], new_types[c], base[c], new[c], limits)
                for c in base_types if c in new_types]

    sides = {"baseline": _side(baseline, base), "current": _side(current, new)}
    before = {r["rule"]: r for r in evaluate(base, rules)[1]}
    after = evaluate(new, rules)[1]
    newly_failed = [{"rule": r["rule"], "severity": r["severity"], "observed": r["observed"]}
                    for r in after if not r["passed"] and before[r["rule"]]["passed"]]
    more_missing = [f["column"] for f in features
                    if f["current_missing_percent"] - f["baseline_missing_percent"] >= limits.missing_points]
    duplicate_rise = sides["current"]["duplicate_percent"] - sides["baseline"]["duplicate_percent"]
    quality = {"newly_failed_rules": newly_failed, "missing_increased": more_missing,
               "duplicate_points_change": round(duplicate_rise, 4)}

    drifted = [f["column"] for f in features if f["severity"] == "significant"]
    categories = [f["column"] for f in features if f.get("categories", {}).get("notable")]
    insufficient = [f["column"] for f in features if f["status"] == "insufficient_data"]
    findings, advice = [], []

    def found(kind, columns, recommendation):
        findings.append({"kind": kind, "columns": columns})
        advice.append(recommendation)

    changed = schema["added"] + schema["removed"] + [c["column"] for c in schema["type_changed"]]
    if changed:
        found("schema_change", changed,
              f"Check that consumers of this dataset handle the changed columns: {', '.join(changed)}.")
    if newly_failed or more_missing or duplicate_rise >= limits.duplicate_points:
        parts = []
        if newly_failed:
            parts.append("newly failing rules: " + ", ".join(r["rule"] for r in newly_failed))
        if more_missing:
            parts.append("more missing values in " + ", ".join(more_missing))
        if duplicate_rise >= limits.duplicate_points:
            parts.append(f"duplicate rows up {duplicate_rise:.1f} points")
        found("quality_degradation", more_missing,
              f"Investigate the data source: {'; '.join(parts)}.")
    if drifted:
        found("distribution_drift", drifted,
              f"Review the evidence for {', '.join(drifted)}. Drift is a measured change; it does not "
              "show a cause or that a model has degraded.")
    if categories:
        found("new_or_missing_categories", categories,
              f"Confirm that the category changes in {', '.join(categories)} are expected.")
    if insufficient:
        found("insufficient_data", insufficient,
              f"Collect more values before judging {', '.join(insufficient)}.")
    if not findings:
        findings.append({"kind": "no_significant_change", "columns": []})

    notes = []
    if baseline.processed_artifact or current.processed_artifact:
        notes.append("At least one version was produced by preprocessing, so differences may come "
                     "from the transformations rather than the source data.")
    if len(features) > 10:
        notes.append("Many columns were tested; some may be flagged by chance.")
    return {**sides, "thresholds": limits.model_dump(), "schema_changes": schema,
            "quality": quality, "features": features, "findings": findings,
            "recommendations": advice, "notes": notes}
