"""Wait for an OpenCTI platform that is still booting.

``OpenCTIConnectorHelper`` health-checks the platform on construction and
raises ``ValueError`` if it isn't reachable. On a fresh stack the connector
boots before OpenCTI's GraphQL API is ready (Elasticsearch init takes a few
minutes), so both entry points retry that construction quietly instead of
crash-looping with a full traceback on every restart.
"""

import logging
import os
import time
from collections.abc import Callable
from typing import TypeVar

logger = logging.getLogger("whisper.startup")

T = TypeVar("T")

# Startup retry budget for the OpenCTI connection. Defaults give ~10 minutes
# (120 × 5s) - generous enough for a cold OpenCTI/Elasticsearch boot, while
# still surfacing a genuinely misconfigured/unavailable platform eventually.
# Overridable via env for slower or faster environments.
_STARTUP_MAX_RETRIES = int(os.environ.get("OPENCTI_STARTUP_MAX_RETRIES", "120"))
_STARTUP_RETRY_DELAY = int(os.environ.get("OPENCTI_STARTUP_RETRY_DELAY", "5"))


def when_reachable(
    action: Callable[[], T],
    max_retries: int | None = None,
    retry_delay: int | None = None,
) -> T:
    """Run ``action``, retrying while the OpenCTI API is still booting.

    pycti raises ``ValueError("OpenCTI API is not reachable...")`` when the
    platform isn't up yet. That's expected on stack startup, so we retry with
    a fixed delay (clean one-line warnings, no traceback) until OpenCTI
    answers or the retry budget is exhausted. Configuration errors (missing
    URL/token) carry a different message and are re-raised immediately rather
    than retried pointlessly.
    """
    max_retries = _STARTUP_MAX_RETRIES if max_retries is None else max_retries
    retry_delay = _STARTUP_RETRY_DELAY if retry_delay is None else retry_delay

    # pycti's health check logs the underlying connection failure at ERROR
    # with a full traceback (logger name "api") on every attempt. Mute it for
    # the duration of the startup wait so the logs show only our clean
    # one-line retry warnings; restore it once OpenCTI answers (or we give up)
    # so genuine API errors during normal operation are still reported.
    api_logger = logging.getLogger("api")
    prior_level = api_logger.level
    api_logger.setLevel(logging.CRITICAL)
    try:
        for attempt in range(1, max_retries + 1):
            try:
                return action()
            except ValueError as exc:
                transient = "not reachable" in str(exc).lower()
                if not transient or attempt >= max_retries:
                    raise
                logger.warning(
                    "OpenCTI API not reachable yet (attempt %d/%d) - "
                    "retrying in %ds. Detail: %s",
                    attempt,
                    max_retries,
                    retry_delay,
                    exc,
                )
                time.sleep(retry_delay)
    finally:
        api_logger.setLevel(prior_level)
    # The loop either returns or raises; this satisfies type checkers.
    raise RuntimeError("exhausted OpenCTI startup retries")
