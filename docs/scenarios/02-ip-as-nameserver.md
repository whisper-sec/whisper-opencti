# Scenario 2 - An IP and its announcing network

**Seed**: an `IPv4-Addr` observable with value `1.1.1.1`.

**Goal**: see which names resolve to an address, where it is, which network
announces it, and which names it is known by.

## What happens in OpenCTI

1. Create observable `IPv4-Addr`, value `1.1.1.1`.
2. **Enrichment → Whisper**.
3. The connector reads the key's quota, runs 8 lookups (7 for an IPv6 address)
   plus the uncharged DNS history, and ships one bundle.

## What the connector does

### The lookups

`<neighbour columns>` stands for `rel`, `label`, `name`, `displayName`,
`orgName` and the four verdict columns.

| Lookup | Query shape |
| --- | --- |
| Threat context | `CALL whisper.context("1.1.1.1") YIELD feeds, actors, techniques, truncated OPTIONAL MATCH (n:IPV4 {name: "1.1.1.1"}) RETURN ...` |
| Hostnames and location | `MATCH (n:IPV4 {name: "1.1.1.1"})-[r:RESOLVES_TO\|SPF_IP\|LOCATED_IN\|HAS_COUNTRY]-(m) RETURN <neighbour columns> LIMIT 50 PER TYPE(r)` |
| Announcing network | `MATCH (n:IPV4 {name: "1.1.1.1"})-[:ANNOUNCED_BY]->(ap:ANNOUNCED_PREFIX)<-[:ROUTES]-(asn:ASN) RETURN ap.name AS prefix, asn.name AS asn, asn.orgName AS orgName, ap.threatScore, ap.threatLevel, ap.isAnycast, ap.isMoas, ap.isWithdrawn, ap.rpkiStatus LIMIT 10` |
| Registered prefix | `MATCH (n:IPV4 {name: "1.1.1.1"})-[:BELONGS_TO]->(p) RETURN p.name AS prefix LIMIT 10` |
| Reverse DNS | `MATCH (n:IPV4 {name: "1.1.1.1"})-[r:HAS_PTR]->(m:HOSTNAME) RETURN <neighbour columns> LIMIT 50 PER TYPE(r)`. Its own lookup, because the graph refuses `HAS_PTR` mixed with other edge types. |
| Catalog (x3) | `whisper.identify`, `whisper.assess`, `whisper.explain` (IPv6 skips `identify`) |
| DNS history (not charged) | `CALL whisper.history.dnsReverse("1.1.1.1", {limit: 200}) ...` |

The prefix lookup is separate from the announcing network lookup, so if one
fails the other still ships.

### How rows become STIX

| Row | Result |
| --- | --- |
| `RESOLVES_TO` from a hostname | `domain-name` SCO, `resolves-to` with the hostname as source, description `RESOLVES_TO` |
| `HAS_COUNTRY`, `LOCATED_IN` | `location` SDO (country, or city and country), `related-to` with the edge name as description |
| announcing network | `autonomous-system` SCO (number, plus operator name when known), `related-to` from the IP, description `ANNOUNCED_BY` |
| `HAS_PTR` | `domain-name` SCO, `related-to`, description `HAS_PTR` |

Cities are read from the readable `displayName`, for example `Sydney, AU`. The
district is dropped, so one city is one OpenCTI location.

### Notes

- `Whisper network context`: the announcing network or networks (more than one
  is normal for anycast), the announced prefix, routing flags (anycast, MOAS,
  withdrawn), RPKI status, the prefix's threat level and score, and a
  registered prefix when it differs from the announced one.
- `Whisper past DNS records`: DNS records that no longer hold, newest first.
- `Whisper graph catalog assessment`: operator, posture and score.
- `Whisper threat intelligence`: when the address has a verdict or listings.
  A public resolver sits on many lists because of the names that resolve to
  it. The Note keeps those apart as feeds naming a host that resolves to the
  address, and the verdict line says what its coverage means (for example
  `known-clean`: a source assessed it and found it clean). A `known-clean`
  verdict gets no Indicator.
- `Whisper results not shown`: if a lookup hit its cap of 50 (for example
  "Whisper found at least 50 hostnames that resolve to it; showing 50."), or the
  DNS history filled its 200 records.

## What you should see in OpenCTI

On the `1.1.1.1` observable, **Knowledge → Relationships** lists the hostnames,
the locations and one `ANNOUNCED_BY` row pointing at the announcing AS.
**Analyses → Notes** lists the Notes above.

## Why `related-to` and a description

STIX has no `nameserver-for` or `announced-by` relationship. A custom type
would be the natural answer, but OpenCTI 7.261215.0 rejected a custom
`nameserver-for`, the same with an extension definition, and
`x-whisper-nameserver-for`, each with "Only stix-core-relationship can be
created through this method". So the connector uses `related-to` and puts the
kind in the `description`.
