import math

import numpy as np
import pandas as pd

from backend.app.services.tabular import present

TOP_VALUES = 20


def _finite(value) -> float | None:
    value = float(value)
    return value if math.isfinite(value) else None


def _spread(values: pd.Series) -> dict:
    return {
        "min": _finite(values.min()), "max": _finite(values.max()),
        "mean": _finite(values.mean()), "median": _finite(values.median()),
    }


def profile_frame(frame: pd.DataFrame, schema: list[dict], size_bytes: int) -> dict:
    rows = len(frame)
    blank = frame.apply(lambda column: column.map(str.strip) == "")
    columns = []
    for column in schema:
        name, kind = column["name"], column["type"]
        values = present(frame[name])
        entry = {
            "name": name, "type": kind,
            "missing_count": rows - len(values),
            "missing_percent": round(100 * (rows - len(values)) / rows, 4) if rows else 0.0,
            "unique_count": int(values.nunique()),
        }
        if kind in ("integer", "float"):
            numbers = values.astype(float)
            finite = numbers[np.isfinite(numbers)]
            entry["non_finite_count"] = len(numbers) - len(finite)
            if len(finite):
                with np.errstate(over="ignore", invalid="ignore"):
                    std = _finite(finite.std()) if len(finite) > 1 else None
                    entry["numeric"] = {**_spread(finite), "std": std}
        elif len(values):
            counts = values.value_counts()
            top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:TOP_VALUES]
            entry["frequencies"] = [{"value": v[:100], "count": int(c)} for v, c in top]
            entry["other_count"] = int(len(values) - sum(c for _, c in top))
            if kind == "string":
                entry["text_length"] = _spread(values.str.len())
                entry["token_count"] = _spread(values.map(lambda v: len(v.split())))
        columns.append(entry)
    return {
        "row_count": rows,
        "column_count": len(frame.columns),
        "duplicate_row_count": int(frame.duplicated().sum()),
        "empty_row_count": int(blank.all(axis=1).sum()),
        "size_bytes": size_bytes,
        "columns": columns,
    }
