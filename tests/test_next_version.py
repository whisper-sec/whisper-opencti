"""Tests for the release auto-tag version logic (tools/next_version.py)."""

import json

import pytest

from tools.next_version import main, next_version


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (["release:major"], "v2.0.0"),
        (["release:minor"], "v1.5.0"),
        (["release:patch"], "v1.4.3"),
        ([], "v1.4.3"),
        (["bug", "enhancement"], "v1.4.3"),
        (["release:skip"], None),
        (["release:skip", "release:major"], None),
        (["release:patch", "release:minor"], "v1.5.0"),
    ],
)
def test_next_version_follows_the_label(labels, expected):
    assert next_version("v1.4.2", labels) == expected


@pytest.mark.parametrize("tag", ["1.4.2", "v1.4", "v1.4.2-rc1", ""])
def test_next_version_rejects_a_tag_it_cannot_bump(tag):
    with pytest.raises(ValueError, match="not a release tag"):
        next_version(tag, [])


def test_next_version_rejects_a_mistyped_release_label():
    with pytest.raises(ValueError, match="release label"):
        next_version("v1.4.2", ["release:mnior"])


def test_main_prints_the_tag_or_nothing(tmp_path, capsys):
    pr = tmp_path / "pr.json"
    pr.write_text(json.dumps({"title": "x", "labels": ["release:minor"]}))
    assert main(["next_version.py", "v1.1.0", str(pr)]) == 0
    assert capsys.readouterr().out == "v1.2.0\n"

    pr.write_text(json.dumps({"labels": ["release:skip"]}))
    assert main(["next_version.py", "v1.1.0", str(pr)]) == 0
    assert capsys.readouterr().out == ""

    # A push to main with no pull request behind it is a patch release.
    pr.write_text(json.dumps({}))
    assert main(["next_version.py", "v1.1.0", str(pr)]) == 0
    assert capsys.readouterr().out == "v1.1.1\n"
