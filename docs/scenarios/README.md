# Sample enrichment scenarios

Three walk-throughs. Each shows:

1. The seed observable in OpenCTI.
2. The lookups the connector sends to Whisper, from
   [src/connector/queries.py](../../src/connector/queries.py).
3. The shape of the rows that come back and how each becomes STIX.
4. What to expect in OpenCTI.

The walk-throughs describe shapes, not captured data. The graph changes, so
counts, verdicts and neighbours differ from run to run. Check types and
descriptions, not exact values.

Every non-empty bundle leads with the `Whisper` author `Identity`
(organization). All other objects except Intrusion Sets are attributed to it:
SDOs, relationships and Notes through `created_by_ref`, SCOs through the
OpenCTI `x_opencti_created_by_ref` custom property.

Every lookup is one request against the key's quota. A domain takes up to 10,
an IPv4 address 8, an IPv6 address 7, an AS number 4. See
[Requests and Quota](../../README.md#requests-and-quota).

| # | Scenario | Demonstrates |
| --- | --- | --- |
| 1 | [Domain DNS + nameserver pivot](./01-domain-dns-pivot.md) | Fact and pivot descriptions, `resolves-to` direction, an IP-shaped `HOSTNAME`, the capped-results Note |
| 2 | [IP and its announcing network](./02-ip-as-nameserver.md) | An IP seed: hostnames, location, announcing AS, network context, reverse DNS |
| 3 | [Threat-listed domain](./03-threat-intel-pivot.md) | The threat intelligence Note, Indicators, Intrusion Sets, web links |

To replicate against your own OpenCTI instance, follow the
[local dev stack quickstart](../../README.md#local-dev-stack) and set a real
`WHISPER_API_KEY` in `.env` first.
