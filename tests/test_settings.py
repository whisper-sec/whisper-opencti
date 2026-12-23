"""Tests for ``src.connector.settings``.

The connector's config is built on the connectors-sdk
``BaseConnectorSettings`` (per the upstream PR review,
OpenCTI-Platform/connectors#6708). These tests pin down the guarantees the
``whisper:`` block and the top-level ``ConnectorSettings`` have to provide:

1. ``WhisperConfig`` requires ``api_url`` / ``api_key`` and raises
   ``ValidationError`` when either is missing.
2. ``api_key`` is a ``SecretStr`` - masked in ``repr``, readable via
   ``get_secret_value()``.
3. ``connector.max_tlp`` defaults to ``TLP:AMBER+STRICT``, and the deprecated
   ``whisper.max_tlp`` is moved to it.
4. ``ConnectorSettings`` exposes the ``whisper:`` block and produces a valid
   helper-config dict (``opencti`` / ``connector`` keys) for pycti.
"""

import traceback

import pytest
from connectors_sdk import ConfigValidationError
from connectors_sdk.models.enums import TLPLevel
from pydantic import SecretStr, ValidationError

from src.connector.settings import BrandFeedSettings, ConnectorSettings, WhisperConfig
from tests.conftest import StubConnectorSettings

# --- WhisperConfig field validation ----------------------------------------


def test_whisper_config_construction_succeeds_with_required_fields():
    w = WhisperConfig(api_url="https://api.whisper.test", api_key="k")
    assert w.api_url == "https://api.whisper.test"
    assert w.api_key.get_secret_value() == "k"


def test_whisper_config_api_key_is_secret():
    # SecretStr keeps the key out of logs / reprs; the connector reads it
    # explicitly via get_secret_value() when building the HTTP client.
    w = WhisperConfig(api_url="https://x", api_key="super-secret")
    assert isinstance(w.api_key, SecretStr)
    assert "super-secret" not in repr(w)
    assert w.api_key.get_secret_value() == "super-secret"


def test_whisper_config_fails_when_api_url_missing():
    with pytest.raises(ValidationError) as exc:
        WhisperConfig(api_key="k")
    assert "api_url" in str(exc.value)


def test_whisper_config_fails_when_api_key_missing():
    with pytest.raises(ValidationError) as exc:
        WhisperConfig(api_url="https://x")
    assert "api_key" in str(exc.value)


@pytest.mark.parametrize(
    "tlp",
    [
        "TLP:WHITE",
        "TLP:CLEAR",
        "TLP:GREEN",
        "TLP:AMBER",
        "TLP:AMBER+STRICT",
        "TLP:RED",
    ],
)
def test_connector_max_tlp_accepts_every_canonical_tlp(make_config, tlp):
    settings = make_config(connector_overrides={"max_tlp": tlp})
    assert settings.connector.max_tlp == TLPLevel(tlp)


def test_whisper_config_indicator_level_defaults_and_validates():
    w = WhisperConfig(api_url="https://x", api_key="k")
    assert w.indicator_min_level == "MEDIUM"
    with pytest.raises(ValidationError):
        WhisperConfig(api_url="https://x", api_key="k", indicator_min_level="SOME")


# --- ConnectorSettings (top-level, via the make_config stub) ----------------


def test_connector_settings_instantiates_from_valid_config():
    # The upstream Verified linter (VC325) requires this file to contain a
    # valid-input ``*Settings()`` instantiation outside any pytest.raises
    # block (it does not scan conftest.py, hence the direct import).
    settings = StubConnectorSettings()
    assert isinstance(settings, ConnectorSettings)
    assert settings.whisper.api_url == "https://api.whisper.test"
    assert settings.whisper.api_key.get_secret_value() == "test-key"
    assert settings.connector.max_tlp == TLPLevel.RED


def test_connector_settings_exposes_whisper_block(make_config):
    settings = make_config()
    assert isinstance(settings, ConnectorSettings)
    assert settings.whisper.api_url == "https://api.whisper.test"
    assert settings.whisper.api_key.get_secret_value() == "test-key"
    assert settings.connector.max_tlp == TLPLevel.RED


def test_connector_settings_default_connector_scope_and_name(make_config):
    settings = make_config()
    assert settings.connector.name == "Whisper"
    assert set(settings.connector.scope) >= {
        "IPv4-Addr",
        "IPv6-Addr",
        "Domain-Name",
        "Autonomous-System",
    }
    # BaseInternalEnrichmentConnectorConfig pins the connector type.
    assert settings.connector.type == "INTERNAL_ENRICHMENT"


@pytest.fixture
def environment(monkeypatch):
    """A complete configuration from environment variables only."""
    for name in ("CONNECTOR_MAX_TLP", "WHISPER_MAX_TLP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENCTI_URL", "http://localhost:8080")
    monkeypatch.setenv("OPENCTI_TOKEN", "token-value")
    monkeypatch.setenv("CONNECTOR_ID", "11111111-1111-1111-1111-111111111111")
    monkeypatch.setenv("WHISPER_API_URL", "https://api.whisper.test")
    monkeypatch.setenv("WHISPER_API_KEY", "k")
    return monkeypatch


def test_max_tlp_defaults_to_amber_strict(environment):
    # Strict by default: nothing marked TLP:RED reaches the Whisper API unless
    # the operator opts in.
    assert ConnectorSettings().connector.max_tlp == TLPLevel.AMBER_STRICT


def test_connector_max_tlp_is_read_from_the_environment(environment):
    environment.setenv("CONNECTOR_MAX_TLP", "TLP:GREEN")
    assert ConnectorSettings().connector.max_tlp == TLPLevel.GREEN


def test_deprecated_whisper_max_tlp_still_applies(environment):
    environment.setenv("WHISPER_MAX_TLP", "TLP:GREEN")
    with pytest.warns(UserWarning, match="Migrating to 'connector.max_tlp'"):
        settings = ConnectorSettings()
    assert settings.connector.max_tlp == TLPLevel.GREEN


def test_connector_max_tlp_wins_over_the_deprecated_name(environment):
    environment.setenv("CONNECTOR_MAX_TLP", "TLP:GREEN")
    environment.setenv("WHISPER_MAX_TLP", "TLP:RED")
    with pytest.warns(UserWarning, match="Using only 'connector.max_tlp'"):
        settings = ConnectorSettings()
    assert settings.connector.max_tlp == TLPLevel.GREEN


@pytest.mark.parametrize("name", ["CONNECTOR_MAX_TLP", "WHISPER_MAX_TLP"])
@pytest.mark.filterwarnings("ignore:Deprecated setting")
def test_mistyped_max_tlp_stops_the_connector_at_startup(environment, name):
    environment.setenv(name, "TLP:AMBRE")
    with pytest.raises(ConfigValidationError):
        ConnectorSettings()


def test_to_helper_config_carries_opencti_and_connector_blocks(make_config):
    helper_config = make_config().to_helper_config()
    assert "opencti" in helper_config
    assert "connector" in helper_config
    # The SDK normalises the URL (it may append a trailing slash).
    assert helper_config["opencti"]["url"].rstrip("/") == "http://localhost:8080"


def test_api_key_from_a_file_with_a_newline():
    assert WhisperConfig(api_url="x", api_key=" k\n").api_key.get_secret_value() == "k"


@pytest.mark.parametrize("settings", [ConnectorSettings, BrandFeedSettings])
def test_invalid_configuration_does_not_print_secrets(settings, monkeypatch):
    """The container log shows this error with its causes on a bad start."""
    # A missing field makes the error quote the block it belongs to.
    monkeypatch.delenv("OPENCTI_URL", raising=False)
    monkeypatch.setenv("OPENCTI_TOKEN", "token-value")
    monkeypatch.setenv("CONNECTOR_TYPE", "STREAM")
    monkeypatch.setenv("WHISPER_API_KEY", "whisper-key-value")
    with pytest.raises(ConfigValidationError) as exc:
        settings()
    printed = "".join(traceback.format_exception(exc.value))
    assert "opencti.url" in printed
    assert "key-value" not in printed
    assert "token-value" not in printed
