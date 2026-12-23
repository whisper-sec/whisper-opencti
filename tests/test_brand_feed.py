"""Tests for the Brand Protection feed import (issue #112)."""

import json
from typing import ClassVar
from unittest.mock import MagicMock

import pytest
import responses
from connectors_sdk import ExternalImportConnector
from pycti import Label

from src import feed_main
from src.connector import startup
from src.connector.brand_feed import (
    BrandFeedClient,
    BrandFeedProcessor,
    select_objects,
)
from src.connector.converter_to_stix import AUTHOR_ID
from src.connector.exceptions import (
    WhisperAuthError,
    WhisperQueryError,
    WhisperQuotaError,
    WhisperTransportError,
)
from src.connector.settings import BrandFeedSettings

API = "https://console.whisper.test/api"


def _indicator(name, severity="medium", **extra):
    return {
        "type": "indicator",
        "spec_version": "2.1",
        "id": f"indicator--{name}",
        "name": name,
        "pattern": f"[domain-name:value = '{name}']",
        "x_whisper_brand": "example.com",
        "x_whisper_severity": severity,
        "x_whisper_type": "typosquat",
        "x_whisper_status": "needs-review",
        "x_whisper_risk_score": 46,
        **extra,
    }


def _domain(name):
    return {"type": "domain-name", "id": f"domain-name--{name}", "value": name}


def _link(source, target, kind="based-on"):
    return {
        "type": "relationship",
        "id": f"relationship--{source}-{target}",
        "relationship_type": kind,
        "source_ref": source,
        "target_ref": target,
    }


BUNDLE = [
    _indicator("examp1e.com", "high"),
    _indicator("exampel.com", "medium"),
    _domain("examp1e.com"),
    _domain("exampel.com"),
    _domain("not-a-finding.com"),
    {"type": "ipv4-addr", "id": "ipv4-addr--1", "value": "192.0.2.1"},
    _link("indicator--examp1e.com", "domain-name--examp1e.com"),
    _link("indicator--exampel.com", "domain-name--exampel.com"),
    _link("domain-name--examp1e.com", "ipv4-addr--1", "resolves-to"),
]


def _settings(**whisper):
    class _Stub(BrandFeedSettings):
        _config: ClassVar[dict] = {
            "opencti": {"url": "http://localhost:8080", "token": "test-token"},
            "connector": {"id": "22222222-2222-2222-2222-222222222222"},
            "whisper": {"api_key": "secret-key", "brand_api_url": API, **whisper},
        }

        @classmethod
        def _load_config_dict(cls, data, handler):
            return handler(cls._config)

    return _Stub()


@pytest.fixture
def helper():
    mock = MagicMock()
    mock.stix2_create_bundle.side_effect = lambda objects: json.dumps(
        [json.loads(o.serialize()) if hasattr(o, "serialize") else o for o in objects]
    )
    mock.send_stix2_bundle.return_value = ["bundle"]
    mock.get_state.return_value = {}
    mock.api.work.initiate_work.side_effect = lambda _id, name: f"work of {name}"
    mock.api.label.read_or_create_unchecked.return_value = {"id": "label-id"}
    mock.api.indicator.list.return_value = []
    return mock


@pytest.fixture
def client():
    mock = MagicMock(spec=BrandFeedClient)
    mock.list_brands.return_value = ["example.com"]
    mock.get_objects.return_value = BUNDLE
    return mock


def _run(helper, client, **whisper):
    """One scheduled run, through the SDK connector as in production."""
    connector = ExternalImportConnector(
        settings=_settings(**whisper), data_processors=[BrandFeedProcessor(client)]
    )
    connector._helper = helper
    connector.state.inject_dependencies(helper)
    for processor in connector.data_processors:
        processor.inject_dependencies(connector.settings, helper, connector.state)
    connector.callback()
    return [json.loads(c.args[0]) for c in helper.send_stix2_bundle.call_args_list]


def _names(objects, kind="indicator"):
    return {o.get("name") or o.get("value") for o in objects if o["type"] == kind}


# --- What is imported -------------------------------------------------------


def test_every_indicator_of_the_bundle_is_imported(helper, client):
    [objects] = _run(helper, client)
    assert _names(objects) == {"examp1e.com", "exampel.com"}
    assert _names(objects, "domain-name") == {"examp1e.com", "exampel.com"}
    assert _names(objects, "ipv4-addr") == {"192.0.2.1"}


def test_minimum_severity_drops_lower_rated_indicators(helper, client):
    [objects] = _run(helper, client, brand_min_severity="high")
    assert _names(objects) == {"examp1e.com"}
    # Nothing may point at an object that was dropped.
    ids = {o["id"] for o in objects}
    for link in (o for o in objects if o["type"] == "relationship"):
        assert {link["source_ref"], link["target_ref"]} <= ids


def test_second_run_sends_the_same_ids(helper, client):
    first, second = _run(helper, client), _run(helper, client)
    assert {o["id"] for o in first[0]} == {o["id"] for o in second[-1]}


def test_severity_type_status_and_brand_become_labels(helper, client):
    [objects] = _run(helper, client)
    [indicator] = [o for o in objects if o.get("name") == "examp1e.com"]
    assert indicator["labels"] == [
        "whisper-brand:example.com",
        "whisper-severity:high",
        "whisper-type:typosquat",
        "whisper-status:needs-review",
    ]
    assert indicator["x_opencti_score"] == 75
    # OpenCTI sets the confidence itself, from the connector user.
    assert "confidence" not in indicator
    assert indicator["x_opencti_main_observable_type"] == "Domain-Name"
    assert indicator["created_by_ref"] == AUTHOR_ID


def test_expiry_counts_from_the_last_scan(helper, client):
    client.get_objects.return_value = [
        _indicator(
            "a.com",
            valid_from="2026-01-01T00:00:00Z",
            modified="2026-12-22T00:00:00Z",
        )
    ]
    [objects] = _run(helper, client)
    assert objects[1]["valid_from"] == "2026-12-22T00:00:00Z"


def _in_opencti(name, *labels, brand="whisper-brand:example.com", revoked=False):
    return {
        "standard_id": f"indicator--{name}",
        "pattern": f"[domain-name:value = '{name}']",
        "revoked": revoked,
        "objectLabel": [{"id": f"id of {v}", "value": v} for v in (brand, *labels)],
    }


def _patches(bundles):
    return {
        o["id"]: o["opencti_field_patch"]
        for objects in bundles
        for o in objects
        if o.get("opencti_operation") == "patch"
    }


def test_no_object_needs_the_bypass_right(helper, client):
    # OpenCTI refuses an update that carries these to a normal connector account.
    helper.api.indicator.list.return_value = [
        _in_opencti("examp1e.com", "whisper-severity:medium")
    ]
    for objects in _run(helper, client):
        assert not [o for o in objects if "opencti_upsert_operations" in o]


def test_labels_of_an_older_severity_and_status_are_removed(helper, client):
    helper.api.indicator.list.return_value = [
        _in_opencti(
            "examp1e.com",
            "whisper-severity:medium",
            "whisper-type:typosquat",
            "whisper-status:watching",
            "whisper-status:needs-review",
            "added-by-an-analyst",
        )
    ]
    assert _patches(_run(helper, client)) == {
        "indicator--examp1e.com": [
            {
                "key": "objectLabel",
                "operation": "remove",
                "value": [
                    "id of whisper-severity:medium",
                    "id of whisper-status:watching",
                ],
            }
        ]
    }


def test_changes_go_out_in_a_bundle_of_their_own(helper, client):
    # Of two entries for one Indicator in a bundle, pycti sends only the last.
    # Next to the patch, the import with the new score would be lost.
    helper.api.indicator.list.return_value = [
        _in_opencti("examp1e.com", "whisper-severity:medium")
    ]
    imported, changes = _run(helper, client)
    assert any(o["id"] == "indicator--examp1e.com" for o in imported)
    assert [o["id"] for o in changes] == ["indicator--examp1e.com"]


def test_nothing_is_patched_when_nothing_changed(helper, client):
    helper.api.indicator.list.return_value = [
        _in_opencti(
            "examp1e.com", "whisper-severity:high", "whisper-status:needs-review"
        )
    ]
    assert len(_run(helper, client)) == 1


def test_lookalike_the_feed_dropped_is_revoked(helper, client):
    helper.api.indicator.list.return_value = [
        _in_opencti("examp1e.com"),
        _in_opencti("dismissed.com"),
        _in_opencti("already.com", "whisper-status:closed", revoked=True),
        # Flagged by the enrichment connector, now and before version 1.2.2.
        _in_opencti("flagged.com", "whisper:malicious-evidenced"),
        _in_opencti("flagged.org", "whisper:critical"),
    ]
    assert _patches(_run(helper, client)) == {
        "indicator--dismissed.com": [
            {"key": "revoked", "value": [True]},
            {"key": "objectLabel", "operation": "add", "value": ["label-id"]},
        ]
    }


def test_lookalike_that_comes_back_is_reactivated(helper, client):
    closed = "whisper-status:closed"
    helper.api.indicator.list.return_value = [
        _in_opencti("examp1e.com", closed, revoked=True),
        _in_opencti("other.com", closed, revoked=True),
    ]
    assert _patches(_run(helper, client)) == {
        "indicator--examp1e.com": [
            {"key": "revoked", "value": [False]},
            {
                "key": "objectLabel",
                "operation": "remove",
                "value": ["id of whisper-status:closed"],
            },
        ]
    }


def test_stored_indicators_are_found_by_the_brand_label(helper, client):
    _run(helper, client)
    [call] = helper.api.indicator.list.call_args_list
    assert call.kwargs["filters"]["filters"] == [
        {
            "key": "objectLabel",
            "values": [Label.generate_id("whisper-brand:example.com")],
        }
    ]


def test_indicators_of_others_are_never_touched(helper, client):
    helper.api.indicator.list.return_value = [
        _in_opencti("foreign.com", brand="someone-elses-label"),
        # Revoked by an analyst: it has no closed label.
        _in_opencti("examp1e.com", revoked=True),
    ]
    assert _patches(_run(helper, client)) == {}


def test_unreadable_feed_revokes_nothing(helper, client):
    helper.api.indicator.list.return_value = [_in_opencti("examp1e.com")]
    client.get_objects.side_effect = WhisperTransportError("HTTP 503")
    assert _run(helper, client) == []


def test_links_in_a_circle_end():
    objects = [
        _indicator("a.com"),
        _domain("a.com"),
        _domain("b.com"),
        _link("indicator--a.com", "domain-name--a.com"),
        _link("domain-name--a.com", "domain-name--b.com", "related-to"),
        _link("domain-name--b.com", "domain-name--a.com", "related-to"),
        _link("domain-name--b.com", "domain-name--missing", "related-to"),
        {"type": "relationship", "id": "relationship--broken"},
    ]
    kept = select_objects(objects, "medium")
    assert len(kept) == 6


# --- Which brands -----------------------------------------------------------


def test_configured_brands_are_used_as_given(helper, client):
    sent = _run(helper, client, brands="example.com,example.org")
    assert [c.args[0] for c in client.get_objects.call_args_list] == [
        "example.com",
        "example.org",
    ]
    client.list_brands.assert_not_called()
    assert len(sent) == 2
    works = [c.args[1] for c in helper.api.work.initiate_work.call_args_list]
    assert works == [
        "Whisper Brand Protection: example.com",
        "Whisper Brand Protection: example.org",
    ]


def _saved_state(helper):
    return [c.args[0] for c in helper.set_state.call_args_list]


def test_successful_run_is_kept_in_the_state(helper, client):
    _run(helper, client)
    [state] = _saved_state(helper)
    assert state["last_run"]


def _works(helper):
    """``{work: (message, failed)}`` as OpenCTI shows them."""
    return {
        c.args[0].removeprefix("work of Whisper Brand Protection: "): (
            c.args[1],
            c.kwargs.get("in_error", False),
        )
        for c in helper.api.work.to_processed.call_args_list
    }


@pytest.mark.parametrize(
    "brands", ["gone.example,example.com", "example.com,gone.example"]
)
def test_failing_brand_is_shown_and_the_others_are_kept(helper, client, brands):
    def objects(brand):
        if brand == "gone.example":
            raise WhisperQueryError("HTTP 404")
        return BUNDLE

    client.get_objects.side_effect = objects
    assert len(_run(helper, client, brands=brands)) == 1
    works = _works(helper)
    assert works["gone.example"] == ("HTTP 404", True)
    assert works["example.com"][1] is False
    assert _saved_state(helper) == []


def test_unreadable_brand_list_is_shown_in_opencti(helper, client):
    client.list_brands.side_effect = WhisperAuthError("the API key was rejected")
    assert _run(helper, client) == []
    assert _works(helper) == {"list of brands": ("the API key was rejected", True)}
    assert _saved_state(helper) == []


@pytest.mark.parametrize("error", [WhisperAuthError("401"), WhisperQuotaError("429")])
def test_rejected_key_or_rate_limit_ends_the_run(helper, client, error):
    client.get_objects.side_effect = error
    assert _run(helper, client, brands="a.example,b.example") == []
    assert client.get_objects.call_count == 1
    assert _saved_state(helper) == []


# --- API client -------------------------------------------------------------


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr("src.connector.whisper_client.DEFAULT_BACKOFF", 0)
    return BrandFeedClient(f"{API}/", "secret-key")


@responses.activate
def test_client_reads_brands_and_bundle(api):
    responses.add(
        responses.GET, f"{API}/brands", json={"brands": [{"domain": "example.com"}, {}]}
    )
    responses.add(
        responses.GET, f"{API}/brands/example.com/stix", json={"objects": BUNDLE}
    )
    assert api.list_brands() == ["example.com"]
    assert api.get_objects("example.com") == BUNDLE
    assert responses.calls[0].request.headers["X-API-Key"] == "secret-key"
    assert responses.calls[0].request.headers["X-Whisper-Client"] == "whisper-opencti"


@responses.activate
@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, WhisperAuthError),
        (403, WhisperAuthError),
        (404, WhisperQueryError),
    ],
)
def test_client_errors_carry_the_reason_but_not_the_key(api, status, error):
    responses.add(
        responses.GET,
        f"{API}/brands",
        json={"error": {"code": "X", "message": "Because."}},
        status=status,
    )
    with pytest.raises(error, match="Because") as exc:
        api.list_brands()
    assert "secret-key" not in str(exc.value)


@responses.activate
def test_client_does_not_wait_out_a_long_rate_limit(api):
    responses.add(
        responses.GET, f"{API}/brands", status=429, headers={"Retry-After": "900"}
    )
    with pytest.raises(WhisperQuotaError, match="retry after 900s"):
        api.list_brands()
    assert len(responses.calls) == 1


@responses.activate
def test_client_retries_a_short_rate_limit(api):
    responses.add(
        responses.GET, f"{API}/brands", status=429, headers={"Retry-After": "0"}
    )
    responses.add(responses.GET, f"{API}/brands", json={"brands": []})
    assert api.list_brands() == []


@responses.activate
def test_client_refuses_an_answer_that_is_not_a_bundle(api):
    responses.add(responses.GET, f"{API}/brands/x.example/stix", json={"ok": True})
    with pytest.raises(WhisperQueryError, match="not a STIX bundle"):
        api.get_objects("x.example")


@responses.activate
def test_client_reports_an_unreachable_api(api):
    with pytest.raises(WhisperTransportError):
        api.list_brands()


# --- Settings and mode selection --------------------------------------------


def test_settings_defaults():
    settings = _settings()
    assert settings.connector.type == "EXTERNAL_IMPORT"
    assert settings.connector.duration_period.total_seconds() == 6 * 3600
    assert settings.whisper.brands == []
    assert settings.whisper.brand_min_severity == "medium"
    assert "secret-key" not in repr(settings)


def test_feed_waits_for_opencti_with_a_single_helper(monkeypatch, client):
    """Each helper pings its own state, so a second one would overwrite it."""
    helper = MagicMock()
    build = MagicMock(
        side_effect=[ValueError("OpenCTI API is not reachable"), helper],
    )
    monkeypatch.setattr(
        "connectors_sdk.connectors.external_import.external_import_connector"
        ".OpenCTIConnectorHelper",
        build,
    )
    monkeypatch.setattr(startup.time, "sleep", lambda _: None)
    monkeypatch.setattr(feed_main, "BrandFeedSettings", _settings)
    monkeypatch.setattr(feed_main, "BrandFeedClient", lambda *_: client)
    feed_main.main()
    assert build.call_count == 2
    helper.schedule_process.assert_called_once()
    assert helper.schedule_process.call_args.kwargs["duration_period"] == 6 * 3600
