# Data Mapping

How WhisperGraph nodes and edges become STIX 2.1 objects in OpenCTI.
This is the reference for what you'll find in the platform after an
enrichment and why.

## Nodes to STIX objects

| Whisper label | STIX object | Notes |
| --- | --- | --- |
| `IPV4` | `ipv4-addr` SCO | |
| `IPV6` | `ipv6-addr` SCO | |
| `HOSTNAME` | `domain-name` SCO | Validated against RFC 1035 first; see below. IP-shaped hostnames are reclassified to the matching IP type. |
| `ASN` | `autonomous-system` SCO | Whisper's `AS13335` form becomes the STIX `number` property (13335), with the AS name attached when Whisper has one. |
| `EMAIL` | `email-addr` SCO | Appears via WHOIS contacts on domains. |
| `COUNTRY` | `location` SDO (country) | From the ISO 3166-1 code. |
| `CITY` | `location` SDO (city) | Whisper's `City, CC` form is split into city and country. |
| `ORGANIZATION` | `identity` SDO (organization) | |
| `REGISTRAR` | `identity` SDO (organization) | IANA registrar IDs are resolved to the registrar's human name. The relationship description tells registrars apart from registrant organizations. |

Labels with no STIX equivalent are not turned into objects: feed sources,
prefixes, RIRs, TLDs, phone numbers, and categories. Where they matter to
an analyst, their content surfaces in notes instead. Feed listings appear
in the threat-intelligence note, prefix and BGP details in the network
context note, and phone contacts in the WHOIS phones note.

## Edges to STIX relationships

| Whisper edge | STIX relationship |
| --- | --- |
| `RESOLVES_TO` | `resolves-to`, always oriented domain to IP |
| Everything else | `related-to`, with the kind in the relationship description |

STIX has no native vocabulary for most infrastructure relationships. Custom
relationship types do not work: OpenCTI 7.261215.0 rejected a custom
`nameserver-for`, the same with an extension definition, and an
`x-whisper-` type. So the connector keeps the semantics in the description
field. Filtering on a description gives you back the precision.

| Description | Meaning |
| --- | --- |
| `a-record`, `aaaa-record` | The domain resolves to the address (relationship `resolves-to`) |
| `cname` | The domain's CNAME target |
| `name-server`, `mx-server` | A nameserver or mail host of the domain |
| `registrar`, `previous-registrar`, `registered-by`, `whois-email` | Registration data |
| `nameserver-for-domain`, `mail-server-for-domain` | A domain the seed serves as nameserver or mail host |
| `subdomain`, `cname-pointing-to-seed` | Domains below or aliased to the seed |
| `links-to-outbound`, `links-to-inbound` | Web links from the seed, or to it |
| `ANNOUNCED_BY`, `HAS_PTR`, `HAS_COUNTRY`, and other graph edge names | IP and AS relationships, named as the graph names them |

When two entities are related in more than one way, the first description
wins.

## Indicators, Intrusion Sets and threat objects

An IP or domain with a verdict that has the coverage `malicious-evidenced`
and a level at or above `WHISPER_INDICATOR_MIN_LEVEL` gets an Indicator with
a STIX pattern, the label `whisper:malicious-evidenced`, `x_opencti_score` 30, 50, 75 or 90
for `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, and a `based-on` relationship to the
observable. OpenCTI sets the confidence itself. Verdicts with the coverage
`known-clean` or `ambiguous` never create one.

A threat actor the graph names becomes an Intrusion Set, with a `related-to`
relationship from the seed. Its ID matches the one the MITRE ATT&CK connector
makes for the same name. ATT&CK techniques are not objects; they appear in
the threat intelligence note.

## Attribution

Every bundle is led by a `Whisper` organization identity. SDOs, notes,
and relationships reference it through `created_by_ref`; observables,
which the STIX spec doesn't allow authorship on, carry it in OpenCTI's
`x_opencti_created_by_ref` property. Either way, filtering by the
Whisper author in the UI isolates everything the connector created. Intrusion
Sets carry no author, so the link joins the actor another connector made.

## Deterministic IDs

STIX object IDs are derived from content: an observable's ID from its
value, a relationship's from its type and endpoints, an Indicator's from its
pattern, and a note's from its title and the seed. That makes re-enrichment
safe: OpenCTI recognizes the IDs and updates in place, also when the text of a
note has changed.

Names that differ only in case, such as a registrar spelled two ways, become
one object, and the first relationship wins. A domain with non-ASCII
characters is looked up in its encoded form (`münchen.de` is looked up as
`xn--mnchen-3ya.de`), and the observable keeps its own spelling.

## Hostname validation

OpenCTI rejects `domain-name` observables that violate RFC 1035, so the
connector validates every hostname before it ships: length limits, label
rules, no underscores. Records like `_dmarc.example.com` (legitimate DNS,
invalid as a general domain name) are dropped from the bundle and listed
in a "dropped DNS records" note on the seed, so the data is visible even
though it can't be an observable.

One quirk to know: WhisperGraph stores a small number of IPs under a
`HOSTNAME` label. The connector detects these at parse time and ships
them as the correct IP observable type.

## Result caps

Enrichment queries are capped so a well-connected seed produces a
readable result, not ten thousand relationships. Each cap applies per edge
type, so one large edge type cannot crowd out the others:

| What | Cap |
| --- | --- |
| Facts about the seed (records, neighbours, reverse DNS) | 50 per edge type |
| Domain pivots (NS-for, MX-for, subdomains, CNAMEs in) | 25 per pivot, with a count lookup when the category is full |
| Web links | 25 per direction |
| Announcing networks of an IP | 10 |
| Lookalike domains listed | 50 |
| Past DNS records listed | 50 |

Everything that hit a cap is named in one note, `Whisper results not shown`:
pivots and web links, with the real count where Whisper gave one; address and
AS lookups that came back with 50 (`Whisper found at least 50 hostnames that
resolve to it; showing 50.`); a domain's own A and AAAA records at 50; and DNS
history that filled its 200 records. Other facts at 50, such as registrars or
WHOIS contacts, are not named.
For the full picture beyond a cap, query WhisperGraph directly with the
same API key; the [Cypher API docs](/docs) cover how.

## Threat data semantics

Threat-listed observables get a note with the evidence chain:

- **Verdict.** The level and score, and what its coverage means:
  `known-clean` (a source assessed it and found it clean), `unassessed` (no
  source has assessed it, which is not the same as clean),
  `malicious-evidenced`, `ambiguous` or `listing-stopped`. When it applies, a
  remark that it is strong enough to block on, or that listings concern single
  URLs.
- **Categories.** Which threat characteristics are attested: malware, C2,
  phishing, scam, spam, bruteforce, scanner, anonymizer, Tor, proxy, VPN,
  and others.
- **Feeds**, in four blocks: threat feeds that name the observable, threat
  feeds that name a host resolving to it, threat feeds the graph did not
  classify ("Whisper did not say which"), and lists that are not about
  threats. A public resolver collects many of the second kind, which is why
  they are kept apart.
- **Unread parts.** If the server could not read the feeds, actors or
  techniques, the note says so, so an empty block is not read as "none".
- **Actors and techniques.**

Two reading rules. First, a missing threat note means Whisper has no
listing for that observable at that granularity, not that the observable
is safe; check the network context note for the prefix-level verdict on
IPs. Second, the verdict is supporting evidence, not proof. The note says
so, and an Indicator is only created when the coverage is
`malicious-evidenced` and the level meets your setting.

## Current limitations

- Enrichment seeds are limited to IPs, domains, and AS numbers. URLs,
  file hashes, and email addresses can't be enriched, though emails
  appear in results.
- ATT&CK techniques are in the threat note only. They are not STIX objects.
- Each seed type has a fixed set of lookups within two hops. Deeper traversals
  (the seed's registrant's other domains, for instance) are a Cypher API
  query away rather than part of the enrichment.
- Relationship semantics live in the description field, not in custom
  relationship types.
- A lookup the key's plan does not include (for example WHOIS contacts) is
  skipped and named in the status line.

## Next steps

- [Enriching Observables](./enrichment.md) — the analyst-facing walkthrough
- [Troubleshooting](./troubleshooting.md) — failure modes and fixes
