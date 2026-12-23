# Enriching Observables

What happens when you enrich an observable with Whisper, type by type,
and how to read the results.

## Triggering an enrichment

Three ways:

- **Manually.** Open a supported observable and trigger **Whisper** from
  the Enrichment panel on the detail page.
- **Automatically.** With `CONNECTOR_AUTO=true`, OpenCTI enriches every
  new in-scope observable as it's created.
- **From a playbook.** The connector works as a playbook step, and the next
  step only sees what it sends, so it always sends on the bundle it received.
  With Whisper data, the received objects come first and the received version
  of the seed wins. Whisper fills in what it lacks. With no data, a TLP
  refusal, a missing value or an unsupported type, the step gets its own bundle
  back unchanged. The work item status still says why.

Enrichment is idempotent. STIX IDs are derived deterministically from
object content, so re-enriching an observable updates what's there
instead of creating duplicates. A note keeps its identity too: its ID comes
from the seed and its title, so new numbers update the note. Run it again
whenever you want current data. Each run spends requests from your quota.

## IP addresses

For an `IPv4-Addr` seed the connector runs 8 lookups. An `IPv6-Addr` seed
runs 7, because the operator lookup (`whisper.identify`) has no data for IPv6.

1. **Threat context.** The verdict, the feeds that list the address, the
   threat actors and the techniques.
2. **Hostnames and location.** Names that resolve to the address, SPF records
   that name it, its country and city. Up to 50 per kind.
3. **Announcing network.** The announced prefix and the AS behind it, up to 10.
   This adds the AS as an observable, an `ANNOUNCED_BY` relationship, and the
   network context note (prefix, anycast, MOAS, withdrawn, RPKI status, and the
   prefix's own threat level).
4. **Registered prefix.** Its own lookup, so a failure here does not lose the
   announcing networks.
5. **Reverse DNS.** The names the address points back to.
6. **Catalog procedures.** See Catalog assessment below.

The DNS history lookup runs as well and is not charged to your quota.

## Domain names

A domain takes up to 10 lookups, plus up to 4 count lookups when a category is
full:

**The domain's own records** (up to 50 per kind): A and AAAA records, CNAME
target, nameservers, mail servers, current and previous registrar, registrant
organization, and WHOIS email contacts. Each relationship is labeled with its
kind, so an A record and an MX record are distinguishable in the UI.
WHOIS contacts need contact data in your plan.

**Pivots through the domain** (25 shown per kind): domains that use the seed
as their nameserver, domains that use it as their mail server, its
subdomains, and hostnames whose CNAME points at it. When there are more, the
`Whisper results not shown` note states the real total.

**Web links** (25 per direction): sites the seed links to and sites that link to
it. The lookup is skipped when the graph reports no links in that direction.

**Supporting context:** the threat intelligence note, a domain profile
(registration, expiry, SPF, DMARC, DKIM, MTA-STS, popularity), the SPF policy
targets, WHOIS phone contacts, past DNS records, and registered lookalike
domains from Whisper's variant search.

## AS numbers

An `Autonomous-System` seed takes 4 lookups: the AS profile, its neighbours
(country, BGP neighbours, other networks of the same operator, up to 50 per
kind), and two catalog procedures (`whisper.assess`, `whisper.explain`). The
profile becomes the `Whisper network profile` note: operator, registry,
network type and scope, AS rank, routed prefixes, announced addresses, the
share of addresses on threat lists, and the highest threat level among its
prefixes.

## Catalog assessment

For every seed the connector runs the canonical whisper.security catalog
procedures: `whisper.identify` (who operates it; IPv4 and domain seeds),
`whisper.assess` (threat posture) and `whisper.explain` (score and a
plain-language explanation). Their signals fold into one "Whisper graph
catalog assessment" note with links to the catalog docs.

Levels follow the [Whisper integration
contract](https://www.whisper.security/docs/integrations/contract). `UNKNOWN`
reads "Not assessed (UNKNOWN): Whisper holds no data on this. That is not a
clean result." Every other level is shown as received. The posture line also
states the coverage: only `known-clean` means clean, `unassessed` does not.
A level the graph did not return gives no line. A procedure that fails does
not block the rest of the enrichment.

## Indicators and threat actors

An IP or domain, seed or neighbour, gets an Indicator when its verdict has the
coverage `malicious-evidenced` and a level at or above
`WHISPER_INDICATOR_MIN_LEVEL` (see [Configuration](./configuration.md)). The
Indicator has a pattern, a score, the label `whisper:malicious-evidenced` and a `based-on`
relationship to the observable. Threat actors the graph names become Intrusion
Sets linked to the seed. The Indicator's `valid_from` is the last listing time, and an Indicator is not revoked if a later verdict is lower; it expires through OpenCTI's own decay rules. Techniques appear only in the threat intelligence
note.

## Notes

Notes carry what doesn't fit the STIX relationship model. All of them attach to
the seed and show up under **Analyses → Notes**. A note is updated in place
when you enrich again.

| Note | Seeds | What it contains |
| --- | --- | --- |
| Threat intelligence | IP, domain | The verdict and its score; first and last listing; threat categories; feeds that name the seed directly, feeds that name a host resolving to it, threat feeds the graph did not classify, and lists that are not about threats; threat actors and techniques |
| Domain profile | domain | Company, registration and expiry, status, SPF, DMARC, DKIM, MTA-STS, popularity rank |
| Past DNS records | IP, domain | Records that no longer hold, newest first |
| Network profile | AS | Operator, registry, type, scope, rank, prefixes, share of listed addresses |
| Network context | IP | Announcing networks, prefixes, routing flags, RPKI status, prefix threat level |
| SPF policy | domain | SPF mechanisms grouped by kind |
| WHOIS phone contacts | domain | Phone numbers from WHOIS, when your plan has contact data |
| Domain variants | domain | Registered lookalike domains, most similar first. Registration alone is not a sign of abuse. |
| Graph catalog assessment | all | Operator identity, posture, score and explanation, catalog docs links |
| Results not shown | all | One note naming every category that hit its cap, with the real total where Whisper gave one, and "at least 50" for address and AS lookups and a domain's A and AAAA records that came back full |
| Dropped DNS records | all | Names such as `_spf.example.com` that fail domain-name validation, with their record types |

## Reading the results

- Every object the connector creates is attributed to the **Whisper**
  author identity. Filter by author to isolate Whisper-sourced intel.
- DNS resolutions use the STIX `resolves-to` relationship. Everything
  else is `related-to`, and the description says which kind it is:
  `name-server`, `mx-server`, `registrar`, `subdomain`, `links-to-outbound`,
  `ANNOUNCED_BY`, and so on. Search or filter on the description to work with
  a specific relationship kind.
- Read the threat note before the Indicator. The note shows which feeds,
  since when, and how Whisper scored it. A listing for a host that merely
  resolves to the seed is weaker than a listing of the seed itself, and the
  note keeps them apart.
- The status line says what is missing. `skipped to stay within quota`,
  `not in the key's plan` and `failed` name the lookups that did not run.

## When nothing comes back

The connector reports a status message on every work item (visible under
**Data → Ingestion → Connectors → Whisper**).

- `No Whisper data for <value>` means every lookup answered and the graph has
  no data anchored at that value. Treat it as "not covered", not "confirmed
  clean". Absence of threat listings at one granularity says nothing about the
  prefix or ASN above it.
- A failed work item means the key was rejected, the quota is spent, or
  Whisper could not be reached at all. It never reads "No Whisper data". See
  [Troubleshooting](./troubleshooting.md).

## Next steps

- [Data Mapping](./data-mapping.md) — the complete label and edge reference
- [Troubleshooting](./troubleshooting.md) — when enrichment fails outright
