"""Entry point of the Brand Protection feed import (``python -m src.feed_main``).

It ships in the same image as the enrichment connector and registers in
OpenCTI as a connector of its own, of type ``EXTERNAL_IMPORT``.
"""

import logging
import sys
import traceback

from connectors_sdk import ExternalImportConnector

from src.connector.brand_feed import BrandFeedClient, BrandFeedProcessor
from src.connector.settings import BrandFeedSettings
from src.connector.startup import when_reachable


class BrandFeedConnector(ExternalImportConnector):
    """The SDK connector, waiting for a platform that is still booting.

    The helper starts its ping thread when it is built, and each ping sends
    the connector state. Only one helper may exist, so the wait belongs around
    the SDK's own construction instead of a second helper before it.
    """

    def _init_dependencies(self) -> None:
        when_reachable(super()._init_dependencies)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = BrandFeedSettings()
    client = BrandFeedClient(
        settings.whisper.brand_api_url, settings.whisper.api_key.get_secret_value()
    )
    BrandFeedConnector(
        settings=settings, data_processors=[BrandFeedProcessor(client)]
    ).start()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
