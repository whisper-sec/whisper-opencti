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

# Feed property → prefix of the label it becomes.
_LABELS: dict[str, str] = {
    "x_whisper_brand": "whisper-brand",
    "x_whisper_severity": "whisper-severity",
    "x_whisper_type": "whisper-type",
    "x_whisper_status": "whisper-status",
}

# Labels that hold one value at a time. An import only ever adds labels, so the
# value an Indicator no longer has is removed with a patch.
_REPLACED = ("whisper-severity:", "whisper-status:")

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
            changes = self._changes(brand, kept)
            self.logger.info(
                "Brand feed read",
                meta={
                    "brand": brand,
                    "indicators": sum(o["type"] == "indicator" for o in kept),
                    "objects": len(kept),
                    "changed": len(changes),
                },
            )
            if kept:
                yield [WHISPER_AUTHOR, *(_to_opencti(o) for o in kept)]
            # A bundle of their own: of two entries for one Indicator in the
            # same bundle, pycti sends only the last.
            if changes:
                yield changes

    def _changes(self, brand: str, kept: list[dict]) -> list[dict]:
        """What an import cannot change on the Indicators of an earlier run.

        - A lookalike the feed no longer reports is revoked. One that the
          enrichment connector also flagged keeps standing: it was found on
          threat feeds, whatever its owner thinks of the likeness.
        - One that an earlier run revoked and the feed reports again is
          reactivated.
        - A severity or status label that no longer holds is removed.
        """
        reported = {o["pattern"]: _labels(o) for o in kept if o["type"] == "indicator"}
        closed = _label("x_whisper_status", CLOSED)
        closed_id = None
        changes = []
        for indicator in self._imported(brand):
            labels = {o["value"]: o["id"] for o in indicator["objectLabel"]}
            patch: list[dict] = []
            if indicator["pattern"] in reported:
                if indicator["revoked"] and closed in labels:
                    patch.append({"key": "revoked", "value": [False]})
                outdated = [
                    label_id
                    for value, label_id in labels.items()
                    if value.startswith(_REPLACED)
                    and value not in reported[indicator["pattern"]]
                ]
                if outdated:
                    patch.append(_label_change("remove", outdated))
            elif not indicator["revoked"] and not any(
                value.startswith("whisper:") for value in labels
            ):
                closed_id = closed_id or self._label_id(closed)
                patch = [
                    {"key": "revoked", "value": [True]},
                    _label_change("add", [closed_id]),
                ]
            if patch:
                changes.append(_patch(indicator, patch))
        return changes

    def _label_id(self, value: str) -> str:
        return self.helper.api.label.read_or_create_unchecked(value=value)["id"]

    def _imported(self, brand: str) -> list[dict]:
        """The Indicators in OpenCTI that carry the brand's label.

        The label is what identifies them. A filter on the author matches
        nothing here: OpenCTI resolves label ids in a filter, but not the
        STIX id of an author.
        """
        label = _label("x_whisper_brand", brand)
        found = self.helper.api.indicator.list(
            filters={
                "mode": "and",
                "filters": [
                    {"key": "objectLabel", "values": [pycti.Label.generate_id(label)]}
                ],
                "filterGroups": [],
            },
            customAttributes="id standard_id pattern revoked objectLabel { id value }",
            getAll=True,
        )
        # What comes back gets changed, so make sure that no Indicator of
        # another source is among it.
        return [
            indicator
            for indicator in found
            if label in {o["value"] for o in indicator.get("objectLabel") or []}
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
    return f"{_LABELS[key]}:{value}".lower()


def _labels(indicator: dict) -> list[str]:
    return [_label(key, indicator[key]) for key in _LABELS if indicator.get(key)]


def _label_change(operation: str, label_ids: list[str]) -> dict:
    return {"key": "objectLabel", "operation": operation, "value": label_ids}


def _patch(indicator: dict, changes: list[dict]) -> dict:
    """Changes to single fields of an Indicator that is already in OpenCTI.

    A plain import cannot make them: it only adds labels, and OpenCTI ignores
    ``revoked`` on an Indicator whose score did not change.
    ``opencti_upsert_operations`` could, but OpenCTI refuses the whole update
    to an account without the bypass right, which a connector should not have.
    """
    return {
        "type": "indicator",
        "spec_version": "2.1",
        "id": indicator["standard_id"],
        "opencti_operation": "patch",
        "opencti_field_patch": changes,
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
        "labels": _labels(stix_object),
    }
    match = _PATTERN_TYPE_RE.match(str(stix_object.get("pattern") or ""))
    observable_type = _OBSERVABLE_TYPES.get(match.group(1)) if match else None
    if observable_type:
        result["x_opencti_main_observable_type"] = observable_type
    return result
