# Scenario 1 - Domain DNS + nameserver pivot

**Seed**: a `Domain-Name` observable with value `dns.google`.

**Goal**: see what infrastructure Whisper knows about a domain: where it
points, who runs it, and which other domains it serves as a nameserver.

## What happens in OpenCTI

1. Create observable `Domain-Name`, value `dns.google`.
2. **Enrichment → Whisper**.
3. The connector reads the key's quota, runs up to 10 lookups, and ships one
   bundle. The status line reads `Enriched dns.google with N STIX objects`,
   with a suffix if a lookup was skipped, failed or is not in the plan.

## What the connector does

### The lookups

The domain is looked up in the graph's spelling: lowercase and, for a non-ASCII name, encoded (`münchen.de` becomes `xn--mnchen-3ya.de`). The observable keeps its own spelling.

Every query starts at one named node and returns named columns. `<neighbour
columns>` below stands for `rel`, `label`, `name`, `displayName`, `orgName`
and the four verdict columns. `LIMIT 50 PER TYPE(r)` caps each edge type on
its own.

| Lookup | Query shape |
| --- | --- |
| Threat context | `CALL whisper.context("dns.google") YIELD feeds, actors, techniques, truncated OPTIONAL MATCH (n:HOSTNAME {name: "dns.google"}) RETURN feeds, actors, techniques, truncated, n.name AS name, <verdict, threat flag and domain profile columns>` |
| DNS records | `MATCH (n:HOSTNAME {name: "dns.google"})-[r:RESOLVES_TO\|ALIAS_OF\|HAS_REGISTRAR\|PREV_REGISTRAR\|NAMESERVER_FOR\|MAIL_FOR\|SPF_INCLUDE\|SPF_IP\|SPF_A\|SPF_MX\|SPF_REDIRECT\|SPF_EXISTS]->(m) RETURN <neighbour columns> LIMIT 50 PER TYPE(r)` |
| Nameservers, mail hosts, subdomains | `MATCH (n:HOSTNAME {name: "dns.google"})<-[r:NAMESERVER_FOR\|MAIL_FOR\|CHILD_OF\|ALIAS_OF]-(m:HOSTNAME) RETURN <neighbour columns> LIMIT 50 PER TYPE(r)` |
| WHOIS contacts | the same shape over `HAS_EMAIL\|HAS_PHONE\|REGISTERED_BY`. Needs contact data in the plan. |
| Catalog (x3) | `CALL whisper.identify(["dns.google"])`, `whisper.assess`, `whisper.explain` |
| Web links (x2) | `MATCH (n:HOSTNAME {name: "dns.google"})-[r:LINKS_TO]->(m:HOSTNAME) RETURN <neighbour columns> LIMIT 25`, and the reverse arrow. Skipped when the seed's `webOutLinks` or `webInLinks` is 0. |
| Lookalikes | `CALL whisper.variants("dns.google", null, true, true) YIELD variant, method, confidence ... ORDER BY confidence DESC, variant LIMIT 51` |
| DNS history (not charged) | `CALL whisper.history.dns("dns.google", {limit: 200}) ...` |

A count lookup (`MATCH ... RETURN count(m) AS total`) runs for a pivot
category only when it came back with 50 rows, so the Note can state the real
total.

### How rows become STIX

| Row | Result |
| --- | --- |
| `RESOLVES_TO` to an `IPV4` | `ipv4-addr` SCO, relationship `resolves-to` from the domain, description `a-record` |
| `RESOLVES_TO` to an `IPV6` | `ipv6-addr` SCO, `resolves-to`, description `aaaa-record` |
| `RESOLVES_TO` to a node labelled `HOSTNAME` whose name is an IP (a Whisper data quirk, for example `8.8.4.4`) | reclassified to an `ipv4-addr` SCO, `resolves-to` |
| inbound `NAMESERVER_FOR` | `domain-name` SCO, `related-to`, description `name-server` |
| outbound `NAMESERVER_FOR` | `domain-name` SCO, `related-to`, description `nameserver-for-domain` (25 shown) |
| `HAS_REGISTRAR`, `PREV_REGISTRAR` | `identity` SDO, `related-to`, descriptions `registrar`, `previous-registrar` |
| a name such as `_dmarc.dns.google` | no SCO. Listed in the `Whisper dropped non-RFC-1035 DNS records` Note |

Custom relationship types such as `nameserver-for` are not an option: OpenCTI
rejects them. The kind is in the relationship `description`.

### Resulting STIX bundle (shape)

```json
{
  "type": "bundle",
  "objects": [
    {"type": "identity", "name": "Whisper", "identity_class": "organization"},
    {"type": "domain-name", "value": "dns.google"},
    {"type": "ipv4-addr", "value": "<resolved address>"},
    {"type": "domain-name", "value": "<domain served by this nameserver>"},
    {
      "type": "relationship",
      "relationship_type": "resolves-to",
      "description": "a-record",
      "source_ref": "domain-name--<dns.google>",
      "target_ref": "ipv4-addr--<resolved address>"
    },
    {
      "type": "relationship",
      "relationship_type": "related-to",
      "description": "nameserver-for-domain",
      "source_ref": "domain-name--<dns.google>",
      "target_ref": "domain-name--<served domain>"
    },
    {"type": "note", "abstract": "Whisper domain profile", "object_refs": ["domain-name--<dns.google>"]}
  ]
}
```

SCO IDs are deterministic, so re-enriching gives the same IDs and OpenCTI
updates what is there. A Note's ID is built from the seed and the abstract, so
a changed count updates the Note instead of adding another.

## Notes you can expect on a domain

`Whisper domain profile`, `Whisper SPF policy`, `Whisper past DNS records`,
`Whisper domain variants`, `Whisper graph catalog assessment`, and
`Whisper threat intelligence` when the graph has a verdict or listings for the
seed. `Whisper WHOIS phone contacts` appears when the plan has contact data.
`Whisper results not shown` appears when a category was cut, for example
`Whisper found <total> subdomains; showing 25.` It also names the domain's own A and AAAA records when they reach 50 (`Whisper found at least 50 addresses it resolves to; showing 50.`) and DNS history that filled its 200 records.

## What you should see in OpenCTI

On the `dns.google` observable, **Knowledge → Relationships** lists the related
IPs, domains and organizations, each with its description. **Analyses → Notes**
lists the Notes above.

## Reproducing this scenario

```bash
make dev-up           # bring up the stack
# Set a real WHISPER_API_KEY in .env, then:
make dev-restart      # reload the connector
# In the OpenCTI UI: create the Domain-Name observable, hit Enrich → Whisper.
```

To run one lookup against the live API without OpenCTI:

```bash
curl -X POST "$WHISPER_API_URL/api/query" \
  -H "X-API-Key: $WHISPER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"MATCH (n:HOSTNAME {name: \"dns.google\"})-[r:RESOLVES_TO]->(m) RETURN type(r) AS rel, labels(m)[0] AS label, m.name AS name LIMIT 8","params":{}}'
```
