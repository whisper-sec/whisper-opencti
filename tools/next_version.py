"""Print the next release tag for a merged pull request.

Used by ``.github/workflows/auto-tag.yml``::

    python3 tools/next_version.py v1.4.2 pr.json

``pr.json`` holds the merged pull request as ``{"labels": ["release:minor"]}``.
Prints the next tag, or nothing when the merge should not be released
(``release:skip``). A merge without a ``release:*`` label is a patch release.
"""

import json
import re
import sys

_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
_PREFIX = "release:"
_BUMPS = ("major", "minor", "patch")


def next_version(last_tag: str, labels: list[str]) -> str | None:
    """Return the tag that follows ``last_tag``, or ``None`` to skip tagging.

    When several ``release:*`` labels are set, ``skip`` wins, then the largest
    bump: the safer reading of an ambiguous request.
    """
    match = _TAG_RE.match(last_tag)
    if not match:
        raise ValueError(f"not a release tag: {last_tag!r}")
    major, minor, patch = (int(part) for part in match.groups())

    requested = {
        label.removeprefix(_PREFIX) for label in labels if label.startswith(_PREFIX)
    }
    unknown = requested - {*_BUMPS, "skip"}
    if unknown:
        raise ValueError(f"unknown release label(s): {sorted(unknown)}")
    if "skip" in requested:
        return None
    bump = next((b for b in _BUMPS if b in requested), "patch")

    if bump == "major":
        return f"v{major + 1}.0.0"
    if bump == "minor":
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(f"usage: {argv[0]} <last-tag> <pr.json>", file=sys.stderr)
        return 2
    with open(argv[2], encoding="utf-8") as handle:
        labels = json.load(handle).get("labels") or []
    tag = next_version(argv[1], labels)
    if tag:
        print(tag)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
