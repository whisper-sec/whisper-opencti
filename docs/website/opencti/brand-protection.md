# Importing Brand Protection Lookalikes

If you track brands in Whisper Brand Protection, the image Whisper publishes
can also import the lookalike domains Whisper finds for them. This is a connector of
its own: it registers in OpenCTI as an external import, next to the enrichment
connector, and runs on a schedule.

Start a second container from the image with another entry point and its own
`CONNECTOR_ID`:

```yaml
  connector-whisper-brand-protection:
    image: ghcr.io/whisper-sec/whisper-opencti:<version> # v1.2.0 or later
    entrypoint: ["python", "-m", "src.feed_main"]
    restart: unless-stopped
    environment:
      - OPENCTI_URL=${OPENCTI_URL}
      - OPENCTI_TOKEN=${OPENCTI_TOKEN}
      - CONNECTOR_ID=${WHISPER_BRAND_CONNECTOR_ID} # not the enrichment connector's ID
      - WHISPER_API_KEY=${WHISPER_API_KEY}
      #- WHISPER_BRANDS=example.com,example.org
      #- WHISPER_BRAND_MIN_SEVERITY=medium
      #- CONNECTOR_DURATION_PERIOD=PT6H
```

The feed import is in Whisper's own image, from version 1.2.0. That image is
private: ask Whisper for access and log in as described in
[Installation](./installation.md). The public image `opencti/connector-whisper`
holds only the enrichment connector.

| Env var | Required | Default | Description |
| --- | --- | --- | --- |
| `OPENCTI_URL`, `OPENCTI_TOKEN` | yes | - | As for the enrichment connector. |
| `CONNECTOR_ID` | yes | - | A UUIDv4 of its own. |
| `WHISPER_API_KEY` | yes | - | A Whisper API key of the account that tracks the brands. Never logged. |
| `WHISPER_BRANDS` | no | every brand the key can read | Brand domains to import, separated by commas. |
| `WHISPER_BRAND_MIN_SEVERITY` | no | `medium` | Lowest severity to import: `medium` or `high`. The feed has no Indicators below medium. |
| `CONNECTOR_DURATION_PERIOD` | no | `PT6H` | Time between two imports, as an ISO 8601 duration. |
| `CONNECTOR_NAME` | no | `Whisper Brand Protection` | Display name in the OpenCTI UI. |
| `WHISPER_BRAND_API_URL` | no | `https://console.whisper.security/api/watchdog/v1` | Base URL of the Brand Protection API. |

Do not set `CONNECTOR_TYPE`. Each entry point sets its own.

## What gets imported

Each lookalike at or above the minimum severity becomes an Indicator with a
pattern, linked to its domain with `based-on`. The addresses and name servers
the feed lists for the domain come along. Lookalikes below the minimum are left
out.

| Feed property | In OpenCTI |
| --- | --- |
| Severity | Score 50 for `medium`, 75 for `high`, 90 for `critical`, and the label `whisper-severity:<severity>` |
| Brand | Label `whisper-brand:<domain>` |
| Type, for example `typosquat` | Label `whisper-type:<type>` |
| Status, for example `needs-review` | Label `whisper-status:<status>` |
| Time of the last scan | `valid_from`, from which OpenCTI counts the expiry |

Later imports update the same objects. When a lookalike changes severity or
status, the next import removes its old label. When the feed no longer reports one, because
someone dismissed it or its severity dropped, its Indicator is revoked and gets
the label `whisper-status:closed`. If the feed reports it again, the Indicator
is reactivated. An Indicator you revoke yourself stays revoked, unless its
severity changes later: OpenCTI then starts it afresh. One that the enrichment
connector flagged as well is left alone. Raising `WHISPER_BRAND_MIN_SEVERITY`
also revokes what falls below it.

## When an import fails

A brand that cannot be read appears as a failed work item with the reason, and
the other brands are still imported. A rejected API key or a rate limit ends the
run, because the next brand would fail the same way. A failed run is not stored
as the last successful one. The connector tries again at the next interval.

## Next steps

- [Configuration](./configuration.md): the enrichment connector's settings
- [Troubleshooting](./troubleshooting.md): failure modes and fixes
