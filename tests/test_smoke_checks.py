"""The live smoke test must name the query and the key that changed (#35)."""

import pytest

from src.connector.whisper_client import CypherResult
from tests.integration.smoke import checks, problems


def _answer(check, rename=None):
    columns = [rename.get(c, c) if rename else c for c in check.columns]
    return CypherResult(columns=columns, rows=[dict.fromkeys(columns, "x")])


@pytest.mark.parametrize("check", checks(), ids=lambda c: c.name)
def test_renamed_key_is_reported_by_query_and_key(check):
    assert problems(check, _answer(check)) == []
    key = check.columns[0]
    [problem] = problems(check, _answer(check, {key: "renamed"}))
    assert check.name in problem and repr(key) in problem


def test_missing_rows_and_empty_values_are_reported():
    check = next(c for c in checks() if c.name == "registered prefix")
    empty = CypherResult(columns=["prefix"], rows=[])
    assert problems(check, empty) == ["registered prefix: no rows"]
    nulls = CypherResult(columns=["prefix"], rows=[{"prefix": None}])
    assert "'prefix' is empty in every row" in problems(check, nulls)[0]
