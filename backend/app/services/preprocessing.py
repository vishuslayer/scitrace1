"""A fixed set of deterministic transformations. No user code is ever executed."""

import math
from typing import Annotated, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from backend.app.errors import AppError
from backend.app.services.csv_validation import CHECKS
from backend.app.services.tabular import present
from preprocessing.cleaner import clean_text

PIPELINE_VERSION = "1"
MAX_CATEGORIES = 50


class _Step(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SelectColumns(_Step):
    op: Literal["select_columns", "drop_columns"]
    columns: list[str] = Field(min_length=1)


class Rows(_Step):
    op: Literal["drop_missing", "drop_duplicates"]
    columns: list[str] | None = Field(None, min_length=1)


class FillMissing(_Step):
    op: Literal["fill_missing"]
    column: str
    strategy: Literal["constant", "mean", "median", "mode"]
    value: str | None = None


class ConvertType(_Step):
    op: Literal["convert_type"]
    column: str
    to: Literal["integer", "float", "boolean", "datetime", "string"]


class OneHot(_Step):
    op: Literal["one_hot_encode"]
    column: str


class Scale(_Step):
    op: Literal["scale"]
    column: str
    method: Literal["minmax", "standard"]


class CleanText(_Step):
    op: Literal["clean_text"]
    column: str
    lowercase: bool = True
    remove_punctuation: bool = True
    remove_numbers: bool = False


Step = Annotated[SelectColumns | Rows | FillMissing | ConvertType | OneHot | Scale | CleanText,
                 Field(discriminator="op")]
STEPS = TypeAdapter(Step)


def _error(message: str) -> AppError:
    return AppError("PREPROCESSING_FAILED", message)


def _numbers(frame: pd.DataFrame, column: str) -> pd.Series:
    values = present(frame[column])
    numbers = pd.to_numeric(values, errors="coerce")
    if values.empty or not numbers.map(math.isfinite).all():
        raise _error(f"Column '{column}' must contain only finite numbers.")
    return numbers.astype(float)


def _apply(frame: pd.DataFrame, step, max_columns: int) -> pd.DataFrame:
    named = getattr(step, "columns", None) or [getattr(step, "column", None)]
    unknown = [c for c in named if c is not None and c not in frame.columns]
    if unknown:
        raise _error(f"Unknown columns: {', '.join(unknown)}.")
    frame = frame.copy()
    op = step.op
    if op == "select_columns":
        return frame[list(dict.fromkeys(step.columns))]
    if op == "drop_columns":
        frame = frame.drop(columns=step.columns)
        if frame.columns.empty:
            raise _error("Every column would be removed.")
        return frame
    if op == "drop_missing":
        subset = frame[step.columns or list(frame.columns)]
        return frame[~subset.apply(lambda c: c.map(str.strip) == "").any(axis=1)]
    if op == "drop_duplicates":
        return frame.drop_duplicates(subset=step.columns)

    column = step.column
    series = frame[column]
    missing = series.map(str.strip) == ""
    if op == "fill_missing":
        if step.strategy == "constant":
            if step.value is None:
                raise _error("A constant fill needs a value.")
            fill = step.value
        elif step.strategy == "mode":
            values = present(series)
            if values.empty:
                raise _error(f"Column '{column}' has no values.")
            fill = sorted(values.mode())[0]  # ties resolve the same way every time
        else:
            numbers = _numbers(frame, column)
            fill = repr(float(getattr(numbers, step.strategy)()))
        frame[column] = series.where(~missing, fill)
    elif op == "convert_type":
        values = present(series)
        if step.to == "string":
            return frame
        if step.to == "integer":  # accept "3.0", refuse "3.5"
            converted = values.map(lambda v: _to_integer(v, column))
        else:
            if not values.map(CHECKS[step.to]).all():
                raise _error(f"Column '{column}' has values that are not {step.to}.")
            converted = values.map({"float": lambda v: repr(float(v)), "boolean": str.lower,
                                    "datetime": str}[step.to])
        frame[column] = converted.reindex(frame.index, fill_value="")
    elif op == "one_hot_encode":
        categories = sorted(present(series).unique())
        if not categories or len(categories) > MAX_CATEGORIES:
            raise _error(f"One-hot encoding needs 1 to {MAX_CATEGORIES} categories in '{column}'.")
        names = [f"{column}={c}" for c in categories]
        if set(names) & set(frame.columns) or len(frame.columns) - 1 + len(names) > max_columns:
            raise _error("Encoded column names collide or exceed the column limit.")
        stripped = series.map(str.strip)
        encoded = pd.DataFrame({n: (stripped == c).map({True: "1", False: "0"})
                                for n, c in zip(names, categories)}, index=frame.index)
        position = frame.columns.get_loc(column)
        return pd.concat([frame.iloc[:, :position], encoded, frame.iloc[:, position + 1:]], axis=1)
    elif op == "scale":
        numbers = _numbers(frame, column)
        if step.method == "minmax":
            centre, spread = numbers.min(), numbers.max() - numbers.min()
        else:
            centre, spread = numbers.mean(), numbers.std(ddof=0)
        scaled = (numbers - centre) / spread if spread else numbers * 0.0
        if not scaled.map(math.isfinite).all():
            raise _error(f"Scaling '{column}' overflowed.")
        frame[column] = scaled.map(lambda v: repr(float(v))).reindex(frame.index, fill_value="")
    elif op == "clean_text":
        def clean(value: str) -> str:
            if step.remove_numbers:
                value = "".join(c for c in value if not c.isdigit())
            value = clean_text(value, step.lowercase, step.remove_punctuation)
            return " ".join(value.split())
        frame[column] = series.map(clean)
    return frame


def _to_integer(value: str, column: str) -> str:
    try:
        return str(int(value))
    except ValueError:
        try:
            number = float(value)
            if number.is_integer() and abs(number) < 2**53:
                return str(int(number))
        except ValueError:
            pass
    raise _error(f"Column '{column}' has values that are not whole numbers.")


def run_steps(frame: pd.DataFrame, steps: list[dict], max_columns: int = 500):
    """Apply steps in order, returning the result and a record of what each one did."""
    history = []
    for order, raw in enumerate(steps, 1):
        step = STEPS.validate_python(raw)
        before = frame.shape
        frame = _apply(frame, step, max_columns)
        history.append({"order": order, "name": step.op,
                        "parameters": step.model_dump(exclude={"op"}),
                        "rows_in": before[0], "rows_out": len(frame),
                        "columns_in": before[1], "columns_out": len(frame.columns)})
    return frame.reset_index(drop=True), history
