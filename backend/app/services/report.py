"""Readable Markdown rendering of a stored comparison report."""


def _text(value) -> str:
    """Neutralise data-derived text so it cannot alter the document structure."""
    flat = " ".join(str(value).split())
    for char in "\\`*_[]<>|#":
        flat = flat.replace(char, "\\" + char)
    return flat


def to_markdown(comparison_id: str, created_at: str, report: dict) -> str:
    base, current = report["baseline"], report["current"]
    lines = ["# Scitrace comparison report", "",
             f"Comparison {comparison_id}, created {created_at}",
             f"Baseline: version {base['number']} ({base['version_id']})",
             f"Current: version {current['number']} ({current['version_id']})",
             "", "## Dataset changes", "", "| Measure | Baseline | Current |", "|---|---|---|"]
    for key in ("row_count", "column_count", "duplicate_rows", "duplicate_percent"):
        lines.append(f"| {key.replace('_', ' ')} | {base[key]} | {current[key]} |")
    schema = report["schema_changes"]
    lines += ["", f"Added columns: {_text(', '.join(schema['added']) or 'none')}",
              f"Removed columns: {_text(', '.join(schema['removed']) or 'none')}"]
    lines += [f"Type change: {_text(c['column'])} ({c['from']} to {c['to']})" for c in schema["type_changed"]]
    lines += ["", "## Findings", ""]
    lines += [f"- {f['kind'].replace('_', ' ')}: {_text(', '.join(f['columns']) or 'dataset as a whole')}"
              for f in report["findings"]]
    lines += ["", "## Features", "",
              "| Column | Samples | Missing % | Method | Statistic | Threshold | Result |",
              "|---|---|---|---|---|---|---|"]
    for f in report["features"]:
        start = (f"| {_text(f['column'])} | {f['baseline_sample']} / {f['current_sample']} "
                 f"| {f['baseline_missing_percent']} / {f['current_missing_percent']} ")
        for t in f["tests"]:
            p = f" (p={t['p_value']:.3g})" if "p_value" in t else ""
            lines.append(start + f"| {t['method']} | {t['statistic']}{p} | {t['threshold']} | {t['severity']} |")
        if not f["tests"]:
            lines.append(start + f"| not tested | | | {f['status'].replace('_', ' ')} |")
        changes = f.get("categories")
        if changes:
            for side in ("new", "missing"):
                if changes[side]["count"]:
                    lines.append(start + f"| {side} categories: {_text(', '.join(changes[side]['examples']))} "
                                         f"| {changes[side]['percent']}% | | |")
    lines += ["", "## Quality differences", ""]
    quality = report["quality"]
    lines += [f"- Newly failed rule: {_text(r['rule'])} ({r['severity']}), {_text(r['observed'])}"
              for r in quality["newly_failed_rules"]]
    lines.append(f"- Duplicate-rate change: {quality['duplicate_points_change']} percentage points")
    lines += ["", "## Recommendations", ""]
    lines += [f"- {_text(r)}" for r in report["recommendations"]] or ["- None."]
    lines += ["", "## Limitations", "", "- Moderate means at least half the threshold."]
    lines += [f"- {n}" for n in report["notes"]]
    lines.append(f"- Thresholds used: {report['thresholds']}".replace("_", "\\_"))
    return "\n".join(lines) + "\n"
