"""Entry point for the Whisper OpenCTI connector.

Constructs:

1. ``ConnectorSettings`` - the connectors-sdk ``BaseConnectorSettings`` model,
   which loads the ``opencti:`` / ``connector:`` / ``whisper:`` config from env
   vars and the optional ``config.yml`` and validates it. ``to_helper_config()``
   produces the dict ``OpenCTIConnectorHelper`` consumes.
2. ``OpenCTIConnectorHelper`` with ``playbook_compatible=True`` - required
   by the v7 internal-enrichment callback contract (issue #65).

Then hands both to ``WhisperConnector.run()``. Wrapped in
``try/traceback/sys.exit(1)`` so Docker reports the container as
``Exited (1)`` on any startup failure rather than silently looping.

A platform that is still booting is waited for, see ``src/connector/startup.py``.
The Brand Protection feed import has its own entry point, ``src/feed_main.py``.
"""

import logging
import sys
import traceback

from pycti import OpenCTIConnectorHelper

from src.connector.connector import WhisperConnector
from src.connector.settings import ConnectorSettings
from src.connector.startup import when_reachable


def _build_helper(
    yaml_config: dict,
    max_retries: int | None = None,
    retry_delay: int | None = None,
) -> OpenCTIConnectorHelper:
    """Construct the helper once the platform answers."""
    return when_reachable(
        lambda: OpenCTIConnectorHelper(yaml_config, playbook_compatible=True),
        max_retries,
        retry_delay,
    )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = ConnectorSettings()
    helper = _build_helper(settings.to_helper_config())
    WhisperConnector(helper=helper, config=settings).run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
