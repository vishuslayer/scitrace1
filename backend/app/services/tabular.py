"""Load a validated CSV as text values. An empty (or whitespace-only) value is missing."""

import codecs
import csv
from pathlib import Path

import pandas as pd


def load_frame(path: Path, delimiter: str = ",", encoding: str = "utf-8") -> pd.DataFrame:
    codec = codecs.lookup("utf-8-sig" if encoding == "utf-8" else encoding).name
    with open(path, encoding=codec, newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter, strict=True)
        names = [name.strip() for name in next(reader)]
        rows = [row for row in reader if row]
    return pd.DataFrame(rows, columns=names, dtype=object)


def present(series: pd.Series) -> pd.Series:
    """Non-missing values with surrounding whitespace removed."""
    stripped = series.map(str.strip)
    return stripped[stripped != ""]
