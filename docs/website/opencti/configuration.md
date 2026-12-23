# Configuration

The connector reads its configuration from environment variables. The
same keys are also accepted in a mounted `config.yml`; environment
variables win when both are set.

## Get an API key

The connector uses the same Whisper API key as the Cypher API and the MCP
server. Get yours from your Whisper account; if you don't have one, sign
up at [whisper.security](https://www.whisper.security). The key is sent in
the `X-API-Key` header on every query and is never written to logs.

Create a dedicated API key for the connector on the
[API keys page](https://console.whisper.security/api-keys) and use it
only here. Usage is then reported per integration, and you can revoke the
connector's access without touching your other keys. Every request also
carries `User-Agent: whisper-opencti/<version>`, `X-Whisper-Client:
whisper-opencti` and `X-Whisper-Client-Version: <version>`. The connector only
reads: every query sends `X-Whisper-Read-Only: true`, and the API then refuses
anything that writes.

## OpenCTI settings

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `OPENCTI_URL` | Yes | – | URL of your OpenCTI platform as reachable from the connector container, for example `http://opencti:8080`. |
| `OPENCTI_TOKEN` | Yes | – | Token of the OpenCTI user the connector acts as. Use a dedicated user in the Connectors group, not the admin token. |

## Connector settings

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `CONNECTOR_ID` | Yes | – | A UUIDv4 unique to this instance. Generate once with `uuidgen` and keep it stable across restarts. |
| `CONNECTOR_NAME` | No | `Whisper` | Display name in the OpenCTI UI. |
| `CONNECTOR_TYPE` | No | `INTERNAL_ENRICHMENT` | Leave as is. The [Brand Protection import](./brand-protection.md) has its own entry point and sets its own type. |
| `CONNECTOR_SCOPE` | No | `IPv4-Addr,IPv6-Addr,Domain-Name,Autonomous-System` | Entity types the connector responds to. Adding unsupported types (for example `Url`) doesn't break anything; those enrichments just return a "not supported" status. |
| `CONNECTOR_AUTO` | No | `false` | If `true`, OpenCTI enriches every new in-scope observable automatically. See the caution below before enabling. |
| `CONNECTOR_LOG_LEVEL` | No | `error` | One of `debug`, `info`, `warning`, `error`. `info` is a good operational default; it includes rate-limit events. |
| `CONNECTOR_MAX_TLP` | No | `TLP:AMBER+STRICT` | The highest TLP marking the connector will enrich. See [The TLP gate](#the-tlp-gate). |

> `CONNECTOR_AUTO=true` means every observable your feeds create triggers
> Whisper queries. On a busy platform that adds up fast. Leave it `false`
> until you've watched your query volume under manual enrichment and know
> it fits your Whisper plan.

## Whisper settings

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `WHISPER_API_URL` | Yes | – | Base URL of the WhisperGraph API: `https://graph.whisper.security`. The connector POSTs Cypher to `<url>/api/query`. |
| `WHISPER_API_KEY` | Yes | – | Your Whisper API key. Spaces and newlines around it are ignored, so a key read from a secret file works. |
| `WHISPER_INDICATOR_MIN_LEVEL` | No | `MEDIUM` | Lowest Whisper verdict level that also creates an Indicator for an IP address or domain. One of `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, `OFF`. See below. |

## The TLP gate

Enriching an observable sends its value to the Whisper API. If an
observable carries a TLP marking above `CONNECTOR_MAX_TLP`, the connector
skips it before any query is made and reports the skip as the work
status in OpenCTI.

Accepted values: `TLP:WHITE`, `TLP:CLEAR`, `TLP:GREEN`, `TLP:AMBER`,
`TLP:AMBER+STRICT`, `TLP:RED` (`TLP:CLEAR` is the TLP 2.0 name for
`TLP:WHITE`). Setting the ceiling to `TLP:RED` disables the gate.

The default, `TLP:AMBER+STRICT`, lets everything through except
`TLP:RED`. Tighten it if your sharing agreements require that marked
indicators never leave the platform. A value that is not in the list stops the
connector at startup.

`WHISPER_MAX_TLP` is the former name of this setting. It still works and logs a
warning. If both are set, `CONNECTOR_MAX_TLP` counts. Versions up to v1.2.0 of
the image from Whisper's own registry, and public images before 7.261014.0, only
read `WHISPER_MAX_TLP`.

## Indicators

A verdict from Whisper also creates a STIX Indicator when two things hold:
the verdict's coverage is `malicious-evidenced`, and its level is at least
`WHISPER_INDICATOR_MIN_LEVEL`. A verdict with the coverage `known-clean` (a
source assessed it and found it clean, as for a public resolver or CDN) or
`ambiguous` never creates one, whatever the level. `OFF` creates none. An
invalid value stops the connector at startup.

`valid_from` is the last listing time. OpenCTI expires an Indicator a fixed
time after `valid_from`, so counting from the first listing would let a
value that has been listed for months arrive expired. The first listing date
is in the description. The score carries the level and changes with it. The
label `whisper:malicious-evidenced` is the same for every level. Versions
1.2.0 and 1.2.1 used a `whisper:<level>` label, which later versions leave
in place. An Indicator is not revoked when a later enrichment finds a lower
verdict. It expires through OpenCTI's own decay rules.

| Level | Score on the Indicator |
| --- | --- |
| `LOW` | 30 |
| `MEDIUM` | 50 |
| `HIGH` | 75 |
| `CRITICAL` | 90 |

## Quota and requests

Every lookup is one request against your key's quota. An enrichment takes up
to 10 requests for a domain, 8 for an IPv4 address, 7 for an IPv6 address and
4 for an AS number. Reading the quota and the DNS history lookup are not
charged. Up to 4 more count lookups run for a domain when a category of
related domains came back full.

| Situation | What the connector does |
| --- | --- |
| Quota is spent | Stops before any lookup. The work item fails with a message naming the limit (hourly or daily) and when it resets. |
| Quota is low | Skips the least important lookups, logs them, and names them in the status line. |
| `Retry-After` above 60 seconds | Does not wait, on any status. On a 429 it counts as a spent quota. On a 5xx it counts as an outage. |
| The server says it could not look (an empty answer with an `-unavailable`, `-not-ready`, `-not-hosted` or `-unattached` advisory) | Reports the lookup as failed. It does not read as "No Whisper data". |
| The plan lacks a data set (for example WHOIS contacts) | Reports `not in the key's plan` and continues with the rest. |
| The key is rejected, or Whisper cannot be reached at all | The work item fails. It does not read "No Whisper data". |

## Timeouts and retries

These are fixed in the connector rather than configurable, and worth
knowing for capacity planning:

| Behavior | Value |
| --- | --- |
| Request timeout | 30 seconds per Whisper query |
| Retries | 3, on HTTP 429, 5xx, and connection errors, with exponential backoff |
| Rate limiting | `Retry-After` is honored up to 60 seconds, on any status; each 429 is logged at `info` level with the wait time |
| Outages | After two failures in a row the remaining lookups are not tried |
| Not retried | Authentication failures (401/403) and query errors fail immediately |

## Verify it works

1. In OpenCTI, create an observable of a supported type, for example an
   `IPv4-Addr` with value `8.8.8.8`.
2. Open it and trigger **Whisper** from the Enrichment panel.
3. Within a few seconds the **Knowledge → Relationships** tab fills with
   the related infrastructure, and **Analyses → Notes** shows the Whisper
   notes for the seed. If the verdict qualified, **Observations →
   Indicators** shows an Indicator.

If nothing appears, the work item's status message in **Data → Ingestion →
Connectors → Whisper** says why; [Troubleshooting](./troubleshooting.md)
covers the common ones.

## Next steps

- [Enriching Observables](./enrichment.md) — what each observable type returns
- [Data Mapping](./data-mapping.md) — the full Whisper-to-STIX reference
