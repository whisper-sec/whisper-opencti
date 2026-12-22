"""Import the Whisper Brand Protection feed.

Whisper publishes the lookalike domains of each tracked brand as a STIX 2.1
bundle. This module fetches the bundle of every configured brand, keeps the
indicators at or above the minimum severity together with the objects they
point at, and sends them to OpenCTI. The SDK's ``ExternalImportConnector``
schedules the runs and stores the time of the last successful one. The entry
point is ``src/feed_main.py``.

The object ids come from the feed, which builds them from the values. A second
import of the same bundle therefore updates the objects it created before. A
lookalike the feed no longer reports, for example because someone dismissed it,
has its Indicator revoked.
"""

import re
from collections.abc import Generator
from typing import Any
from urllib.parse import quote

import pycti
import requests
from connectors_sdk import BaseDataProcessor, ExternalImportConnectorState
from pycti import OpenCTIConnectorHelper

from src.connector.converter_to_stix import (
    AUTHOR_ID,
    LEVEL_SCORE,
    WHISPER_AUTHOR,
    replace_label,
)
from src.connector.exceptions import (
    WhisperAuthError,
    WhisperClientError,
    WhisperQueryError,
    WhisperQuotaError,
    WhisperTransportError,
)
from src.connector.settings import BrandFeedSettings
from src.connector.whisper_client import (
    build_session,
    client_headers,
    request_failure,
)

# Status label of an Indicator this import revoked, so that a later import can
# tell it from one an analyst revoked.
CLOSED = "closed"

# A bundle holds every lookalike of the brand and can run to several megabytes.
_TIMEOUT = 120.0

# Feed property → prefix of the label it becomes, and the values that can
# change from one import to the next.
_LABELS: dict[str, tuple[str, tuple[str, ...]]] = {
    "x_whisper_brand": ("whisper-brand", ()),
    "x_whisper_severity": ("whisper-severity", ("medium", "high")),
    "x_whisper_type": ("whisper-type", ()),
    "x_whisper_status": (
        "whisper-status",
        (
            "needs-review",
            "watching",
            "escalated",
            "takedown-requested",
            "taken-down",
            CLOSED,
        ),
    ),
}

_OBSERVABLE_TYPES: dict[str, str] = {
    "domain-name": "Domain-Name",
    "ipv4-addr": "IPv4-Addr",
    "ipv6-addr": "IPv6-Addr",
    "url": "Url",
}
_PATTERN_TYPE_RE = re.compile(r"^\[([a-z0-9-]+):value")


class BrandFeedClient:
    """Reads the Brand Protection API."""

    def __init__(self, api_url: str, api_key: str) -> None:
        self._api_url = api_url.rstrip("/")
        self._api_key = api_key
        self._session = build_session()

    def list_brands(self) -> list[str]:
        """The brand domains the key can read."""
        brands = self._get("/brands").get("brands") or []
        return [b["domain"] for b in brands if isinstance(b, dict) and b.get("domain")]

    def get_objects(self, brand: str) -> list[dict]:
        """The objects of the brand's STIX bundle."""
        objects = self._get(f"/brands/{quote(brand, safe='')}/stix").get("objects")
        if not isinstance(objects, list):
            raise WhisperQueryError(f"the feed of {brand} is not a STIX bundle")
        return [
            o for o in objects if isinstance(o, dict) and o.get("id") and o.get("type")
        ]

    def _get(self, path: str) -> dict:
        try:
            response = self._session.get(
                f"{self._api_url}{path}",
                headers=client_headers(self._api_key),
                timeout=_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise request_failure("the Brand Protection API", exc) from None
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None
        if status == 200 and isinstance(body, dict):
            return body

        detail = _error_message(body)
        if status == 401:
            raise WhisperAuthError(f"the API key was rejected (HTTP 401): {detail}")
        if status == 403:
            raise WhisperAuthError(
                f"the API key may not read this feed (HTTP 403): {detail}"
            )
        if status == 429:
            wait = response.headers.get("Retry-After")
            hint = f"; retry after {wait}s" if wait else ""
            raise WhisperQuotaError(f"rate limited (HTTP 429){hint}")
        if status >= 500:
            raise WhisperTransportError(f"HTTP {status} after retries")
        raise WhisperQueryError(f"HTTP {status}: {detail}")


def _error_message(body: Any) -> str:
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        error = error.get("message")
    return str(error)[:200] if error else "no further detail"


class BrandFeedProcessor(
    BaseDataProcessor[BrandFeedSettings, ExternalImportConnectorState]
):
    """One work item per brand: fetch the bundle, filter it, send it."""

    work_name = "Whisper Brand Protection feed"

    def __init__(self, client: BrandFeedClient) -> None:
        self._client = client
        self._failed: list[str] = []

    def inject_dependencies(
        self,
        settings: BrandFeedSettings,
        helper: OpenCTIConnectorHelper,
        state: ExternalImportConnectorState,
    ) -> None:
        super().inject_dependencies(settings, helper, state)
        self.helper = helper

    def process(self) -> None:
        """Import every brand, then fail the run if one of them failed.

        Raising after the import keeps the brands that worked, and still keeps
        this run from being stored as the last successful one.
        """
        self._failed = []
        super().process()
        if self._failed:
            raise WhisperTransportError(f"not imported: {', '.join(self._failed)}")

    def collect(self) -> Generator[tuple[str, list[dict]], None, None]:
        """Yield each brand's objects. One failing brand does not stop the rest."""
        brands = self.settings.whisper.brands
        if not brands:
            try:
                brands = self._client.list_brands()
            except WhisperClientError as exc:
                self._report_failure("list of brands", exc)
                return
        if not brands:
            self.logger.warning("The API key can read no brand, nothing to import")
        for brand in brands:
            try:
                objects = self._client.get_objects(brand)
            except WhisperClientError as exc:
                self._report_failure(brand, exc)
                if isinstance(exc, (WhisperAuthError, WhisperQuotaError)):
                    return  # the next brand would fail the same way
                continue
            yield brand, objects

    def _report_failure(self, subject: str, exc: WhisperClientError) -> None:
        """Show the failure in OpenCTI as a failed work item.

        The SDK opens a work item only when it sends something, so without
        this the failure would be in the container log alone.
        """
        self._failed.append(f"{subject} ({exc})")
        self.logger.error(
            "Brand feed could not be read", meta={"brand": subject, "error": str(exc)}
        )
        work = self.helper.api.work
        work_id = work.initiate_work(
            self.helper.connect_id, f"Whisper Brand Protection: {subject}"
        )
        work.to_processed(work_id, str(exc), in_error=True)

    def transform(
        self, data: Generator[tuple[str, list[dict]], None, None]
    ) -> Generator[list[Any], None, None]:
        min_severity = self.settings.whisper.brand_min_severity
        for brand, objects in data:
            self.work_name = f"Whisper Brand Protection: {brand}"
            kept = select_objects(objects, min_severity)
            reported = {o["pattern"] for o in kept if o["type"] == "indicator"}
            changes = [
                *self._close_unreported(brand, reported),
                *self._reopen_reported(brand, reported),
            ]
            self.logger.info(
                "Brand feed read",
                meta={
                    "brand": brand,
                    "indicators": sum(o["type"] == "indicator" for o in kept),
                    "objects": len(kept),
                    "revoked_or_reopened": len(changes),
                },
            )
            if kept or changes:
                yield [WHISPER_AUTHOR, *(_to_opencti(o) for o in kept), *changes]

    def _close_unreported(self, brand: str, reported: set[str]) -> list[dict]:
        """Revoke the Indicators of lookalikes the feed no longer reports.

        One that the enrichment connector also flagged keeps standing: it was
        found on threat feeds, whatever its owner thinks of the likeness.
        """
        gone = [
            indicator
            for indicator in self._imported(brand, revoked=False)
            if indicator["pattern"] not in reported
            and not any(
                label["value"].startswith("whisper:")
                for label in indicator.get("objectLabel") or []
            )
        ]
        if not gone:
            return []
        closed = self.helper.api.label.read_or_create_unchecked(
            value=_label("x_whisper_status", CLOSED)
        )
        mark = {"key": "objectLabel", "operation": "add", "value": [closed["id"]]}
        return [_set_revoked(indicator, True, mark) for indicator in gone]

    def _reopen_reported(self, brand: str, reported: set[str]) -> list[dict]:
        """Reactivate what an earlier import revoked and the feed reports again."""
        closed = self._imported(
            brand, revoked=True, label=_label("x_whisper_status", CLOSED)
        )
        return [_set_revoked(i, False) for i in closed if i["pattern"] in reported]

    def _imported(
        self, brand: str, *, revoked: bool, label: str | None = None
    ) -> list[dict]:
        """The Indicators in OpenCTI that carry the brand's label.

        The label is what identifies them. A filter on the author matches
        nothing here: OpenCTI resolves label ids in a filter, but not the
        STIX id of an author.
        """
        labels = [_label("x_whisper_brand", brand), *([label] if label else [])]
        filters = [
            {"key": "revoked", "values": [str(revoked).lower()]},
            *(
                {"key": "objectLabel", "values": [pycti.Label.generate_id(value)]}
                for value in labels
            ),
        ]
        found = self.helper.api.indicator.list(
            filters={"mode": "and", "filters": filters, "filterGroups": []},
            customAttributes="id standard_id pattern objectLabel { id value }",
            getAll=True,
        )
        # What comes back gets revoked or reactivated, so make sure that no
        # Indicator of another source is among it.
        return [
            indicator
            for indicator in found
            if set(labels) <= {o["value"] for o in indicator.get("objectLabel") or []}
        ]


def select_objects(objects: list[dict], min_severity: str) -> list[dict]:
    """The indicators to import and everything they lead to.

    The feed also lists every lookalike below medium severity as a bare
    domain, thousands per brand. Those carry no finding, so they stay out.
    """
    by_id = {o["id"]: o for o in objects}
    kept = {
        o["id"]
        for o in objects
        if o["type"] == "indicator"
        and o.get("pattern")
        and _score(o) >= _score_of(min_severity)
    }
    links = [
        o
        for o in objects
        if o["type"] == "relationship"
        and o.get("source_ref") in by_id
        and o.get("target_ref") in by_id
    ]
    found = True
    while found:
        reached = [r for r in links if r["id"] not in kept and r["source_ref"] in kept]
        found = bool(reached)
        for link in reached:
            kept |= {link["id"], link["target_ref"]}
    return [o for o in objects if o["id"] in kept]


def _score_of(severity: object) -> int:
    return LEVEL_SCORE.get(str(severity or "").upper(), 0)


def _score(indicator: dict) -> int:
    return _score_of(indicator.get("x_whisper_severity"))


def _label(key: str, value: object) -> str:
    # OpenCTI stores labels in lowercase and builds their id from that.
    return f"{_LABELS[key][0]}:{value}".lower()


def _set_revoked(indicator: dict, revoked: bool, *also: dict) -> dict:
    """A change to one field of an Indicator that is already in OpenCTI.

    A plain import cannot do this: OpenCTI ignores ``revoked`` on an Indicator
    whose score did not change.
    """
    return {
        "type": "indicator",
        "spec_version": "2.1",
        "id": indicator["standard_id"],
        "opencti_operation": "patch",
        "opencti_field_patch": [{"key": "revoked", "value": [revoked]}, *also],
    }


def _to_opencti(stix_object: dict) -> dict:
    """Add the author, and the score and labels OpenCTI shows."""
    if stix_object["type"] == "relationship":
        return {**stix_object, "created_by_ref": AUTHOR_ID}
    if stix_object["type"] != "indicator":
        return {**stix_object, "x_opencti_created_by_ref": AUTHOR_ID}
    result = {
        **stix_object,
        "created_by_ref": AUTHOR_ID,
        "x_opencti_score": _score(stix_object),
        # OpenCTI expires an Indicator a fixed time after ``valid_from``, and
        # the feed sets that to the day the lookalike was first seen.
        "valid_from": stix_object.get("modified") or stix_object.get("valid_from"),
        "labels": [_label(k, stix_object[k]) for k in _LABELS if stix_object.get(k)],
    }
    outdated = [
        operation
        for key, (prefix, values) in _LABELS.items()
        if values and stix_object.get(key)
        for operation in replace_label(prefix, str(stix_object[key]), values)[
            "opencti_upsert_operations"
        ]
    ]
    result["opencti_upsert_operations"] = outdated
    match = _PATTERN_TYPE_RE.match(str(stix_object.get("pattern") or ""))
    observable_type = _OBSERVABLE_TYPES.get(match.group(1)) if match else None
    if observable_type:
        result["x_opencti_main_observable_type"] = observable_type
    return result
