"""Connector configuration, built on the OpenCTI ``connectors-sdk``.

Per the upstream PR review (OpenCTI-Platform/connectors#6708), the connector
now uses the SDK's ``BaseConnectorSettings`` rather than a hand-rolled
``pydantic-settings`` model. The ``opencti:`` and ``connector:`` blocks come
from the SDK base classes; the ``whisper:`` block carries the
connector-specific configuration.

The SDK loads values from environment variables and an optional ``config.yml``
(see ``config.yml.sample``); ``to_helper_config()`` produces the dict consumed
by ``OpenCTIConnectorHelper``.
"""

from datetime import timedelta
from typing import Annotated, Literal

from connectors_sdk import (
    BaseConfigModel,
    BaseConnectorSettings,
    BaseExternalImportConnectorConfig,
    BaseExternalImportConnectorSettings,
    BaseInternalEnrichmentConnectorConfig,
    DeprecatedField,
    ListFromString,
)
from connectors_sdk.models.enums import TLPLevel
from pydantic import BeforeValidator, ConfigDict, Field, SecretStr

__all__ = [
    "BrandFeedConfig",
    "BrandFeedSettings",
    "ConnectorSettings",
    "WhisperConfig",
]

_DEFAULT_SCOPE = ["IPv4-Addr", "IPv6-Addr", "Domain-Name", "Autonomous-System"]


# A validation error quotes the rejected input by default. For a missing field
# that is the whole block, API key and OpenCTI token included.
_HIDE_INPUT = ConfigDict(hide_input_in_errors=True)

# Keys from mounted secret files often end with a newline.
_ApiKey = Annotated[
    SecretStr,
    BeforeValidator(lambda v: v.strip() if isinstance(v, str) else v),
]


class _WhisperConnectorConfig(BaseInternalEnrichmentConnectorConfig):
    """``connector:`` block - defaults specific to this connector."""

    name: str = Field(default="Whisper", description="Connector display name.")
    scope: ListFromString = Field(
        default=_DEFAULT_SCOPE,
        description="Observable types this connector enriches.",
    )
    max_tlp: TLPLevel = Field(
        default=TLPLevel.AMBER_STRICT,
        description=(
            "The highest TLP of the observables the connector may enrich. "
            "Observables marked above it are skipped and never sent to Whisper. "
            "Set 'TLP:RED' to disable the gate."
        ),
    )


class WhisperConfig(BaseConfigModel):
    """``whisper:`` block - Whisper graph API settings."""

    api_url: str = Field(
        description=(
            "Base URL of the Whisper graph API, e.g. "
            "'https://graph.whisper.security'. The connector POSTs Cypher "
            "to '<api_url>/api/query'."
        ),
        examples=["https://graph.whisper.security"],
    )
    api_key: _ApiKey = Field(
        description="Whisper API key, sent in the X-API-Key header. Never logged.",
        examples=["whisper-0123456789abcdef0123456789abcdef"],
    )
    # The SDK moves the value to ``connector.max_tlp``, unless that is set too.
    max_tlp: str | None = DeprecatedField(
        deprecated="Use 'CONNECTOR_MAX_TLP' in the 'connector' section instead.",
        new_namespace="connector",
        new_namespaced_var="max_tlp",
        description="Former name of 'CONNECTOR_MAX_TLP'.",
    )
    indicator_min_level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL", "OFF"] = Field(
        default="MEDIUM",
        description=(
            "Lowest Whisper verdict level that also creates an Indicator for "
            "an IP address or domain. Set 'OFF' to create none."
        ),
        examples=["MEDIUM", "HIGH", "OFF"],
    )


class ConnectorSettings(BaseConnectorSettings):
    """Top-level settings: OpenCTI + connector blocks (from the SDK) + whisper."""

    model_config = _HIDE_INPUT

    connector: _WhisperConnectorConfig = Field(default_factory=_WhisperConnectorConfig)
    whisper: WhisperConfig = Field(default_factory=WhisperConfig)


# --- Brand Protection feed import (src/feed_main.py) -------------------------


class _BrandFeedConnectorConfig(BaseExternalImportConnectorConfig):
    """``connector:`` block of the feed import."""

    name: str = Field(
        default="Whisper Brand Protection", description="Connector display name."
    )
    scope: ListFromString = Field(
        default=["indicator"], description="Object types this connector imports."
    )
    duration_period: timedelta = Field(
        default=timedelta(hours=6),
        description="Time between two imports, as an ISO 8601 duration.",
    )


class BrandFeedConfig(BaseConfigModel):
    """``whisper:`` block of the feed import."""

    api_key: _ApiKey = Field(
        description="Whisper API key, sent in the X-API-Key header. Never logged.",
        examples=["whisper-0123456789abcdef0123456789abcdef"],
    )
    brand_api_url: str = Field(
        default="https://console.whisper.security/api/watchdog/v1",
        description="Base URL of the Whisper Brand Protection API.",
    )
    brands: ListFromString = Field(
        default=[],
        description=(
            "Brand domains to import, separated by commas. Empty imports every "
            "brand the API key can read."
        ),
        examples=["example.com,example.org"],
    )
    brand_min_severity: Literal["medium", "high"] = Field(
        default="medium",
        description=(
            "Lowest severity to import. The feed itself holds indicators from "
            "medium upwards."
        ),
    )


class BrandFeedSettings(BaseExternalImportConnectorSettings):
    """Top-level settings of the feed import."""

    model_config = _HIDE_INPUT

    connector: _BrandFeedConnectorConfig = Field(
        default_factory=_BrandFeedConnectorConfig
    )
    whisper: BrandFeedConfig = Field(default_factory=BrandFeedConfig)
