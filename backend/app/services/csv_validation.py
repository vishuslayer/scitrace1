"""Streaming CSV validation and type inspection. File contents are only ever parsed."""

import codecs
import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from backend.app.errors import AppError

ENCODINGS = ("utf-8", "utf-16", "cp1252", "latin-1")
DELIMITERS = (",", ";", "\t", "|")
csv.field_size_limit(1024 * 1024)


@dataclass
class CsvSummary:
    row_count: int
    column_count: int
    schema: list[dict]
    delimiter: str
    encoding: str


def _is_int(v: str) -> bool:
    digits = v.lstrip("+-")
    # A leading zero (e.g. a postcode "00123") is an identifier, not a number.
    return digits.isascii() and digits.isdigit() and (digits == "0" or digits[0] != "0")


def _is_float(v: str) -> bool:
    try:
        float(v)
    except ValueError:
        return False
    digits = v.lstrip("+-")
    return not (len(digits) > 1 and digits[0] == "0" and digits[1].isdigit())


def _is_datetime(v: str) -> bool:
    try:
        datetime.fromisoformat(v)
    except ValueError:
        return False
    return len(v) >= 10


CHECKS = {
    "integer": _is_int,
    "float": _is_float,
    "boolean": lambda v: v.lower() in ("true", "false"),
    "datetime": _is_datetime,
}


def validate_csv(
    path: Path, max_rows: int, max_columns: int, delimiter: str | None = None, encoding: str = "utf-8"
) -> CsvSummary:
    if encoding not in ENCODINGS:
        raise AppError("UNSUPPORTED_ENCODING", f"Encoding must be one of {', '.join(ENCODINGS)}.")
    if delimiter is not None and delimiter not in DELIMITERS:
        raise AppError("UNSUPPORTED_DELIMITER", "Delimiter must be a comma, semicolon, tab or pipe.")
    if path.stat().st_size == 0:
        raise AppError("EMPTY_FILE", "The uploaded file is empty.")
    codec = codecs.lookup("utf-8-sig" if encoding == "utf-8" else encoding).name
    try:
        with open(path, encoding=codec, newline="") as handle:
            first = handle.readline(1024 * 1024)
            if delimiter is None:
                # The most frequent candidate in the header line; comma for one column.
                delimiter = max(DELIMITERS, key=first.count) if any(d in first for d in DELIMITERS) else ","
            handle.seek(0)
            return _scan(csv.reader(handle, delimiter=delimiter, strict=True),
                         max_rows, max_columns, delimiter, encoding)
    except UnicodeError:
        raise AppError("ENCODING_ERROR", f"The file is not valid {encoding}. Choose another encoding.")
    except csv.Error as error:
        raise AppError("MALFORMED_CSV", f"The CSV could not be parsed: {error}.")


def _scan(reader, max_rows, max_columns, delimiter, encoding) -> CsvSummary:
    header = next(reader, None)
    if not header or all(not h.strip() for h in header):
        raise AppError("NO_HEADER", "The file has no header row.")
    if any("\x00" in h for h in header):
        raise AppError("BINARY_FILE", "The file looks binary, not CSV.")
    names = [h.strip() for h in header]
    if len(names) > max_columns:
        raise AppError("TOO_MANY_COLUMNS", f"The file has more than {max_columns} columns.")
    if any(not n for n in names):
        raise AppError("BLANK_COLUMN_NAME", "Every column needs a name.")
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise AppError("INVALID_DATASET_SCHEMA", "The CSV has duplicate column names.",
                       details={"columns": duplicates})

    candidates = [set(CHECKS) for _ in names]
    missing = [0] * len(names)
    rows = 0
    for row in reader:
        if not row:  # blank line
            continue
        if len(row) != len(names):
            raise AppError("MALFORMED_ROW", "A row has the wrong number of fields.",
                           details={"line": reader.line_num, "expected": len(names), "found": len(row)})
        rows += 1
        if rows > max_rows:
            raise AppError("TOO_MANY_ROWS", f"The file has more than {max_rows} rows.")
        for i, value in enumerate(row):
            if "\x00" in value:
                raise AppError("BINARY_FILE", "The file looks binary, not CSV.")
            value = value.strip()
            if not value:
                missing[i] += 1
            elif candidates[i]:
                candidates[i] = {t for t in candidates[i] if CHECKS[t](value)}
    if rows == 0:
        raise AppError("NO_DATA_ROWS", "The file has a header but no data rows.")

    schema = []
    for i, name in enumerate(names):
        kind = "string"
        if missing[i] < rows:
            kind = next((t for t in CHECKS if t in candidates[i]), "string")
        schema.append({"name": name, "type": kind, "nullable": missing[i] > 0})
    return CsvSummary(rows, len(names), schema, delimiter, encoding)
