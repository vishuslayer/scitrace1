import pytest

from backend.app.errors import AppError
from backend.app.services.csv_validation import validate_csv


def check(tmp_path, content: bytes, rows=100, columns=10, **options):
    path = tmp_path / "f.csv"
    path.write_bytes(content)
    return validate_csv(path, rows, columns, **options)


def test_types_nulls_and_delimiter(tmp_path):
    result = check(tmp_path, b"\xef\xbb\xbfid;zip;price;ok;day;empty\n1;00123;2.5;true;2026-01-02;\n-2;9;;False;2026-02-03;\n")
    assert result.delimiter == ";" and result.row_count == 2
    assert [c["type"] for c in result.schema] == ["integer", "string", "float", "boolean", "datetime", "string"]
    assert [c["nullable"] for c in result.schema] == [False, False, True, False, False, True]
    assert result.schema[0]["name"] == "id"


def test_quoted_newlines_and_latin1(tmp_path):
    assert check(tmp_path, b'a,b\n"x\ny",1\n').row_count == 1
    assert check(tmp_path, b"name\ncaf\xe9\n", encoding="latin-1").row_count == 1


@pytest.mark.parametrize("content, code", [
    (b"", "EMPTY_FILE"),
    (b"\n", "NO_HEADER"),
    (b"a,b\n", "NO_DATA_ROWS"),
    (b"a,a\n1,2\n", "INVALID_DATASET_SCHEMA"),
    (b"a,\n1,2\n", "BLANK_COLUMN_NAME"),
    (b"a,b\n1\n", "MALFORMED_ROW"),
    (b'a,b\n"1,2\n', "MALFORMED_CSV"),
    (b"a\n\x00\x01\n", "BINARY_FILE"),
    (b"a\n\xff\xfe\n", "ENCODING_ERROR"),
])
def test_rejections(tmp_path, content, code):
    with pytest.raises(AppError) as error:
        check(tmp_path, content)
    assert error.value.code == code


@pytest.mark.parametrize("limits, code", [({"rows": 1}, "TOO_MANY_ROWS"), ({"columns": 1}, "TOO_MANY_COLUMNS")])
def test_limits(tmp_path, limits, code):
    with pytest.raises(AppError) as error:
        check(tmp_path, b"a,b\n1,2\n3,4\n", **limits)
    assert error.value.code == code
