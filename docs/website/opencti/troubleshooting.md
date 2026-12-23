# Troubleshooting

The failure modes we see in practice, in the order you're likely to hit
them.

## The connector doesn't appear in OpenCTI

Check the container logs first:

```bash
docker logs connector-whisper
```

- A crash loop at startup is almost always configuration: missing
  `OPENCTI_URL`, `OPENCTI_TOKEN`, or an invalid `CONNECTOR_ID`.
- If the container runs but OpenCTI doesn't list the connector, it can't
  reach RabbitMQ. Confirm the connector is on the same Docker network as
  the platform and that the platform's RabbitMQ settings are what the
  connector received at registration.
- A registration failure mentioning a schema or version mismatch means
  the connector release doesn't match your platform version. Check
  [Requirements](./requirements.md) and pull the matching release.

You can confirm registration from the API:

```bash
curl -fsS -X POST http://localhost:8080/graphql \
  -H "Authorization: Bearer $OPENCTI_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"{ connectors { name active connector_scope } }"}'
```

## Enrichment runs but nothing appears

Open **Data → Ingestion → Connectors → Whisper** and click the work item.
The connector writes a status message on every job:

| Status | Meaning | What to do |
| --- | --- | --- |
| `No Whisper data for <value>` | Every lookup answered and the graph has no data anchored at that value | Nothing is wrong. Remember this means "not covered", not "clean". |
| `... skipped to stay within quota: ...` | The key's quota was low, so the least important lookups were not run | Wait for the quota to reset, or use a key with more. The skipped lookups are also in the connector log. |
| `... not in the key's plan: ...` | The plan does not include that data, for example WHOIS contacts | Nothing is wrong. The rest of the enrichment shipped. |
| `... stopped early: <reason>; not run: a, b; failed: c` | The run stopped (a spent quota, a rejected key, or two outages in a row). The lookups after the stop are under `not run`, those that tried and failed under `failed`. | Check the connector log for the error. |
| `... failed: ...` | Those lookups did not answer, or the server said it could not look | Check the connector log for the error. An empty answer with an `-unavailable`, `-not-ready`, `-not-hosted` or `-unattached` advisory is a failure, not "no data". |
| `entity type '...' not supported` | The observable type isn't an enrichment seed | Only IPs, domains, and AS numbers can be enriched. Remove other types from `CONNECTOR_SCOPE` to stop the noise. |
| A TLP message naming the marking and your ceiling | The observable's TLP marking is above `CONNECTOR_MAX_TLP` | Working as intended. Raise the ceiling in [Configuration](./configuration.md) only if your sharing rules allow it. |

## Quota errors

A work item that fails with `the daily request quota of the Whisper API key is
spent; it resets at <time>` (or `hourly`) means the key has no requests left.
The connector reads the quota first and stops before sending any lookup. Wait
for the reset time or use a key with more quota. An enrichment takes up to 10
requests for a domain, 8 for an IPv4 address, 7 for an IPv6 address and 4 for
an AS number.

A `Retry-After` above 60 seconds from the API is not waited for, on any
status. On a 429 it is treated as a spent quota. On a 5xx it counts as an
outage.

## Authentication errors

If the key holds characters a request header cannot carry, the work item fails
with `the API key holds characters that a request header cannot carry`. The
message does not quote the key. Spaces and newlines around the key are
ignored, so look for other stray characters.

`WhisperAuthError` in the logs or work status means the Whisper API
rejected your key. The work item fails; it does not read "No Whisper data".
Auth failures are not retried. Re-set
`WHISPER_API_KEY` and restart the container. If a fresh key still fails,
verify the key works outside the connector:

```bash
curl -fsS https://graph.whisper.security/api/query \
  -H "X-API-Key: $WHISPER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"MATCH (n:ASN {name: \"AS15169\"}) RETURN n.name"}'
```

## Rate limiting and timeouts

The connector retries HTTP 429 and 5xx responses three times with
backoff, honoring the `Retry-After` header up to 60 seconds. Each 429 is logged at `info`
level with the wait time, so set `CONNECTOR_LOG_LEVEL=info` if you want
rate-limit visibility.

Persistent `WhisperTransportError` after retries means the API stayed
unreachable or rate-limited for the whole retry budget. After two failures in
a row the connector stops trying the remaining lookups, and if none answered
the work item fails. Check your
outbound connectivity to `graph.whisper.security` and your plan's query
quota. If you recently enabled `CONNECTOR_AUTO`, that's the usual
suspect: every new observable from your feeds is now a Whisper query.

## Enrichments don't trigger at all

The Enrichment panel only offers connectors whose scope matches the
observable's type. Confirm the type is in `CONNECTOR_SCOPE` and that the
connector shows `Started` in the UI. Automatic enrichment additionally
requires `CONNECTOR_AUTO=true` at the connector and an enrichment-enabled
setting on the platform side.

## Still stuck

Turn `CONNECTOR_LOG_LEVEL` up to `debug`, reproduce once, and capture the
logs. Then [contact Whisper](https://www.whisper.security/contactus) with
the log excerpt, your connector version, and your OpenCTI platform
version. Those three things answer most tickets in one round trip.
