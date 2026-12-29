"""Configurable quality rules. Missing values are judged only by max_missing."""

import re
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.services.tabular import present

NEEDS_COLUMN = {"required_column", "max_missing", "unique", "allowed_values", "range", "pattern"}


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    type: Literal["required_column", "max_missing", "unique", "allowed_values", "range",
                  "pattern", "no_duplicate_rows"]
    severity: Literal["warning", "critical"] = "warning"
    column: str | None = None
    max_percent: float = Field(0, ge=0, le=100)
    values: list[str] | None = None
    min: float | None = None
    max: float | None = None
    pattern: str | None = Field(None, max_length=200)

    @model_validator(mode="after")
    def complete(self):
        if self.type in NEEDS_COLUMN and not self.column:
            raise ValueError(f"{self.type} needs a column")
        if self.type == "allowed_values" and not self.values:
            raise ValueError("allowed_values needs values")
        if self.type == "range":
            if self.min is None and self.max is None:
                raise ValueError("range needs min or max")
            if self.min is not None and self.max is not None and self.min > self.max:
                raise ValueError("min is greater than max")
        if self.type == "pattern":
            if not self.pattern:
                raise ValueError("pattern needs a pattern")
            try:
                re.compile(self.pattern)
            except re.error as error:
                raise ValueError(f"invalid pattern: {error}")
        return self


def evaluate(frame: pd.DataFrame, rules: list[dict]) -> tuple[str, list[dict]]:
    results = [_check(frame, Rule(**rule)) for rule in rules]
    failed = {r["severity"] for r in results if not r["passed"]}
    if not results:
        status = "not_checked"
    else:
        status = "failed" if "critical" in failed else "warning" if failed else "passed"
    return status, results


def _result(rule: Rule, passed: bool, expected: str, observed: str, affected: int | None) -> dict:
    return {
        "rule": rule.name, "type": rule.type, "column": rule.column, "severity": rule.severity,
        "passed": bool(passed), "expected": expected, "observed": observed, "affected_rows": affected,
        "explanation": f"{'Met' if passed else 'Not met'}: expected {expected}; observed {observed}.",
    }


def _check(frame: pd.DataFrame, rule: Rule) -> dict:
    rows, name = len(frame), rule.column
    if rule.type == "no_duplicate_rows":
        count = int(frame.duplicated().sum())
        percent = 100 * count / rows if rows else 0
        return _result(rule, percent <= rule.max_percent, f"at most {rule.max_percent}% duplicate rows",
                       f"{percent:.4g}% ({count} rows)", count)
    if name not in frame.columns:
        return _result(rule, False, f"column '{name}' to exist", "column not found", None)
    if rule.type == "required_column":
        return _result(rule, True, f"column '{name}' to exist", "column found", 0)

    values = present(frame[name])
    if rule.type == "max_missing":
        count = rows - len(values)
        percent = 100 * count / rows if rows else 0
        return _result(rule, percent <= rule.max_percent, f"at most {rule.max_percent}% missing",
                       f"{percent:.4g}% missing", count)
    if rule.type == "unique":
        count = int(values.duplicated(keep=False).sum())
        return _result(rule, count == 0, "unique values", f"{count} rows share a value", count)
    if rule.type == "allowed_values":
        bad = values[~values.isin(rule.values)]
        examples = ", ".join(repr(v[:40]) for v in sorted(bad.unique())[:5]) or "none"
        return _result(rule, bad.empty, f"only {rule.values}", f"other values: {examples}", len(bad))
    if rule.type == "range":
        numbers = pd.to_numeric(values, errors="coerce")
        inside = numbers.notna()
        if rule.min is not None:
            inside &= numbers >= rule.min
        if rule.max is not None:
            inside &= numbers <= rule.max
        count = int((~inside).sum())
        return _result(rule, count == 0, f"numbers from {rule.min} to {rule.max}",
                       f"{count} values outside or not numeric", count)
    matcher = re.compile(rule.pattern)
    count = int(values.map(lambda v: matcher.fullmatch(v) is None).sum())
    return _result(rule, count == 0, f"values matching {rule.pattern!r}", f"{count} do not match", count)
