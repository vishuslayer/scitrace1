"""Profiling, rules and transformations on synthetic data with hand-worked answers."""

import pandas as pd
import pytest
from pydantic import ValidationError

from backend.app.errors import AppError
from backend.app.services.preprocessing import run_steps
from backend.app.services.profiling import profile_frame
from backend.app.services.quality import Rule, evaluate


def frame(**columns):
    return pd.DataFrame(columns, dtype=object)


DATA = frame(age=["10", "20", "", "30", "10"], city=["a", "b", "b", " ", "a"])
SCHEMA = [{"name": "age", "type": "integer"}, {"name": "city", "type": "string"}]


def test_profile_values():
    profile = profile_frame(DATA, SCHEMA, 42)
    assert (profile["row_count"], profile["duplicate_row_count"], profile["empty_row_count"]) == (5, 1, 0)
    age, city = profile["columns"]
    assert (age["missing_count"], age["missing_percent"], age["unique_count"]) == (1, 20.0, 3)
    assert age["numeric"] == {"min": 10, "max": 30, "mean": 17.5, "median": 15,
                              "std": pytest.approx(9.574271)}
    assert city["frequencies"] == [{"value": "a", "count": 2}, {"value": "b", "count": 2}]
    assert city["text_length"]["mean"] == 1


def test_profile_handles_non_finite_and_blank_rows():
    data = frame(x=["nan", "inf", "1"], y=["", "", ""])
    profile = profile_frame(data, [{"name": "x", "type": "float"}, {"name": "y", "type": "string"}], 1)
    assert profile["columns"][0]["non_finite_count"] == 2
    assert profile["columns"][0]["numeric"]["mean"] == 1
    assert profile_frame(frame(x=[""]), [{"name": "x", "type": "string"}], 1)["empty_row_count"] == 1


@pytest.mark.parametrize("rule, passed, affected", [
    ({"type": "required_column", "column": "age"}, True, 0),
    ({"type": "required_column", "column": "nope"}, False, None),
    ({"type": "max_missing", "column": "age", "max_percent": 20}, True, 1),
    ({"type": "max_missing", "column": "age", "max_percent": 19}, False, 1),
    ({"type": "unique", "column": "age"}, False, 2),
    ({"type": "allowed_values", "column": "city", "values": ["a"]}, False, 2),
    ({"type": "range", "column": "age", "min": 10, "max": 30}, True, 0),
    ({"type": "range", "column": "age", "max": 25}, False, 1),
    ({"type": "range", "column": "city", "min": 0}, False, 4),
    ({"type": "pattern", "column": "age", "pattern": r"\d{2}"}, True, 0),
    ({"type": "no_duplicate_rows"}, False, 1),
])
def test_rules(rule, passed, affected):
    _, [result] = evaluate(DATA, [{"name": "r", **rule}])
    assert (result["passed"], result["affected_rows"]) == (passed, affected)
    assert result["expected"] and result["observed"] and result["explanation"]


def test_gate_status():
    bad = {"name": "u", "type": "unique", "column": "age"}
    good = {"name": "c", "type": "required_column", "column": "age"}
    assert evaluate(DATA, [])[0] == "not_checked"
    assert evaluate(DATA, [good])[0] == "passed"
    assert evaluate(DATA, [good, bad])[0] == "warning"
    assert evaluate(DATA, [good, {**bad, "severity": "critical"}])[0] == "failed"


@pytest.mark.parametrize("rule", [
    {"type": "range", "column": "a"}, {"type": "range", "column": "a", "min": 2, "max": 1},
    {"type": "pattern", "column": "a", "pattern": "("}, {"type": "unique"},
    {"type": "run_python", "column": "a"},
])
def test_invalid_rules(rule):
    with pytest.raises(ValidationError):
        Rule(name="r", **rule)


def run(data, *steps):
    return run_steps(data, list(steps))[0]


def test_row_and_column_steps():
    assert len(run(DATA, {"op": "drop_duplicates"})) == 4
    assert len(run(DATA, {"op": "drop_missing"})) == 3
    assert list(run(DATA, {"op": "drop_columns", "columns": ["age"]})) == ["city"]
    assert list(run(DATA, {"op": "select_columns", "columns": ["city", "age"]})) == ["city", "age"]


def test_value_steps():
    fill = lambda strategy, **kw: run(DATA, {"op": "fill_missing", "column": "age",
                                             "strategy": strategy, **kw})["age"][2]
    assert (fill("mean"), fill("median"), fill("mode"), fill("constant", value="0")) == ("17.5", "15.0", "10", "0")
    converted = run(frame(a=["1.0", "", "3"]), {"op": "convert_type", "column": "a", "to": "integer"})
    assert list(converted["a"]) == ["1", "", "3"]
    scaled = run(DATA, {"op": "scale", "column": "age", "method": "minmax"})
    assert list(scaled["age"]) == ["0.0", "0.5", "", "1.0", "0.0"]
    standard = run(frame(a=["1", "3"]), {"op": "scale", "column": "a", "method": "standard"})
    assert list(standard["a"]) == ["-1.0", "1.0"]
    encoded = run(DATA, {"op": "one_hot_encode", "column": "city"})
    assert list(encoded) == ["age", "city=a", "city=b"]
    assert list(encoded["city=b"]) == ["0", "1", "1", "0", "0"]
    cleaned = run(frame(t=["Hi,  THERE 42!"]), {"op": "clean_text", "column": "t", "remove_numbers": True})
    assert cleaned["t"][0] == "hi there"


def test_history_order_and_input_untouched():
    before = DATA.copy()
    result, history = run_steps(DATA, [{"op": "drop_duplicates"}, {"op": "drop_missing"}])
    assert [(h["order"], h["name"], h["rows_in"], h["rows_out"]) for h in history] == [
        (1, "drop_duplicates", 5, 4), (2, "drop_missing", 4, 2)]
    pd.testing.assert_frame_equal(DATA, before)


@pytest.mark.parametrize("step", [
    {"op": "scale", "column": "city", "method": "minmax"},
    {"op": "convert_type", "column": "city", "to": "integer"},
    {"op": "drop_columns", "columns": ["nope"]},
    {"op": "drop_columns", "columns": ["age", "city"]},
    {"op": "fill_missing", "column": "age", "strategy": "constant"},
])
def test_step_errors(step):
    with pytest.raises(AppError):
        run(DATA, step)
