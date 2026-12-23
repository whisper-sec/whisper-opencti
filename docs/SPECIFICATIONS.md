# System Specifications

Behaviour spec: **Feature → Specification → Behaviour details**. Each Specification is one observable behaviour with its trigger, effects and outcome paths. Every test should trace to a Specification here, and every Specification should have a test. Code is referenced by file and function name, never by line number. Test files are named in each feature's source comment.

## Index

- [Connector Registration & Message Dispatch](#feature-connector-registration--message-dispatch) - the v7 callback, scope and AS value
- [TLP Marking Enforcement](#feature-tlp-marking-enforcement) - refuse to enrich above `connector.max_tlp`
- [Playbooks](#feature-playbooks) - the received bundle is always sent on
- [Lookups, Quota & Status Line](#feature-lookups-quota--status-line) - requests per seed, quota rules, what the status line says
- [Domain-Name Enrichment](#feature-domain-name-enrichment) - facts, pivots, web links, lookalikes
- [IP Address Enrichment](#feature-ip-address-enrichment) - hostnames, location, announcing networks, reverse DNS
- [Autonomous-System Enrichment](#feature-autonomous-system-enrichment) - AS profile and neighbours
- [Threat Intelligence Note, Indicators & Intrusion Sets](#feature-threat-intelligence-note-indicators--intrusion-sets) - the verdict and what it creates
- [Catalog Assessment Note](#feature-catalog-assessment-note) - `whisper.identify`, `whisper.assess`, `whisper.explain`
- [Profile, Context & Policy Notes](#feature-profile-context--policy-notes) - domain profile, network profile and context, SPF, WHOIS phones, past DNS, lookalikes
- [Capped Results Note](#feature-capped-results-note) - one Note for every category that hit its cap
- [Dropped Non-RFC-1035 DNS Record Note](#feature-dropped-non-rfc-1035-dns-record-note) - names OpenCTI cannot store
- [Bundle Shipping & Status](#feature-bundle-shipping--status) - empty results, the "Enriched" line
- [Whisper API Client](#feature-whisper-api-client) - transport, retries, error mapping, quota read
- [Row → Node Translation](#feature-row--node-translation) - label mapping, IP-shaped hostnames, RFC 1035
- [STIX Bundle Assembly](#feature-stix-bundle-assembly) - deterministic IDs, author, self-loop guard
- [Connector Configuration](#feature-connector-configuration) - `opencti:`, `connector:`, `whisper:` blocks
- [Brand Protection Feed Import](#feature-brand-protection-feed-import) - lookalike domains of tracked brands, on a schedule
- [OpenCTI Startup Retry](#feature-opencti-startup-retry) - quiet retry while OpenCTI boots

---

## Feature: Connector Registration & Message Dispatch
<!-- source: src/main.py, src/connector/connector.py, src/connector/queries.py; verified: read; tests/test_connector.py, tests/test_settings.py; date: 2026-12-22 -->

### Specification: OpenCTI Enrichment Callback

- **Trigger**: the worker delivers a v7 internal-enrichment message (an **Enrich → Whisper** click or a playbook node). `WhisperConnector.run` registers `_process_message` with `helper.listen`.
- **Third parties**: none until the TLP and scope guards pass.
- **State changes**: none until the flow reaches `_enrich_observable`.

**Behaviour details**

- **Success**: when `enrichment_entity` is present, passes the TLP guard and its `entity_type` is in `supported_entity_types()` (`IPv4-Addr`, `IPv6-Addr`, `Domain-Name`, `Autonomous-System`), control passes to `_enrich_observable`. The payload carries the entity, its STIX form and the bundle's objects, so no read-back to OpenCTI is needed.
- **Missing payload**: an empty `enrichment_entity` returns `missing enrichment_entity in v7 callback payload`. No bundle is sent.
- **Unsupported type, real-time request** (`event_type` set): returns `entity type '<type>' not supported by Whisper enrichment`. No Whisper call, no bundle.
- **No value**: an observable with no value returns `observable '<id>' has no value to enrich`.

### Specification: Autonomous-System Value

- **Trigger**: `entity_type == "Autonomous-System"` in `_enrich_observable`.
- **Behaviour**: OpenCTI shows an AS by its name (for example `Google LLC`), and the graph knows it as `AS<number>`. The connector builds `AS<number>` from the observable's `number` field. If `number` is absent and the value does not parse as `AS<digits>`, it returns `observable '<id>' has no AS number to enrich` and sends nothing.

---

## Feature: TLP Marking Enforcement
<!-- source: src/connector/connector.py (_extract_and_check_markings), src/connector/settings.py; verified: read; tests/test_connector.py, tests/test_settings.py; date: 2026-12-23 -->

### Specification: Refuse Enrichment Above `connector.max_tlp`

- **Trigger**: every `_process_message`, before the scope check.
- **Third parties**: none. The gate exists so a value above the ceiling never reaches the Whisper API, because the connector's key could otherwise leak intel to a less-trusted Whisper account.

**Behaviour details**

- **Pass**: each `objectMarking` entry with `definition_type == "TLP"` is checked with the SDK's `InternalEnrichmentConnector.is_entity_tlp_allowed`. Non-TLP markings are ignored. The default ceiling is `TLP:AMBER+STRICT` (`CONNECTOR_MAX_TLP`). A custom TLP marking is refused, because it cannot be compared.
- **Refuse**: a marking above the ceiling raises `WhisperTlpError`. `_process_message` logs a warning and returns the message as the status (`observable TLP marking 'TLP:RED' exceeds connector.max_tlp=amber+strict`). No Whisper request is made and no bundle is sent.

---

## Feature: Playbooks
<!-- source: src/connector/connector.py (_process_message, _nothing_added, _send_passthrough_bundle, _ship, _merge); verified: read; tests/test_connector.py; date: 2026-12-23 -->

### Specification: The Received Bundle Is Always Sent On

- **Why**: the next step of a playbook only sees what this connector sends. A step that returns nothing loses the entity.
- **Trigger**: a message with no `event_type` is a playbook hop. A message with `event_type` is a real-time click.

**Behaviour details**

- **With Whisper data**: `_ship` sends `_merge(received, added)`. The received objects come first. For an object in both lists, such as the seed, the received version wins and Whisper's fills in what it lacks. Received objects without an `id` are dropped from the merge.
- **No data, TLP refusal, missing value or no AS number** (`_nothing_added`): a playbook hop gets its own `stix_objects` back unchanged through `helper.stix2_create_bundle` and `helper.send_stix2_bundle(..., cleanup_inconsistent_bundle=True)`. The status string is the reason (`No Whisper data for ...`, the TLP message, and so on), and the pass-through message is not used. A real-time click sends nothing.
- **Out-of-scope type, playbook hop**: `_send_passthrough_bundle` returns `playbook pass-through: forwarded N STIX object(s)`. Whisper is not contacted.
- **Out-of-scope type, real-time click**: only the "not supported" message.
- **Empty**: no `stix_objects` means no bundle, and returns `playbook pass-through: no stix_objects to forward` (out-of-scope type only).

---

## Feature: Lookups, Quota & Status Line
<!-- source: src/connector/lookups.py, src/connector/whisper_client.py (Quota), src/connector/enrichment.py; verified: read; tests/test_lookups.py, tests/test_whisper_client.py, tests/test_connector.py; date: 2026-12-22 -->

### Specification: One `LookupRun` per Enrichment

- **Trigger**: `_enrich_observable` creates a `LookupRun`, calls `start()`, runs `enrich`, then calls `finish()`.
- **Third parties**: Whisper graph API. One Cypher request per lookup, plus the quota read.
- **Effect**: nothing is written to OpenCTI by this feature. It decides which lookups run and what the status line says.

**Requests per seed**

| Seed | Charged lookups | Not charged |
|---|---|---|
| `Domain-Name` | 10 (threat context, DNS records, nameservers/mail/subdomains, WHOIS contacts, three catalog procedures, outbound and inbound web links, lookalikes), plus up to 4 count lookups | quota read, DNS history |
| `IPv4-Addr` | 8 (threat context, hostnames and location, announcing network, registered prefix, reverse DNS, three catalog procedures) | quota read, DNS history |
| `IPv6-Addr` | 7 (as IPv4, without `whisper.identify`) | quota read, DNS history |
| `Autonomous-System` | 4 (AS profile, neighbours, `whisper.assess`, `whisper.explain`) | quota read |

A web-link lookup is skipped when the seed's own `webOutLinks` or `webInLinks` is 0. A count lookup runs only for a pivot category that came back full (see Capped Results Note).

**Behaviour details**

- **Quota read**: `start()` calls `whisper.quota()` through `WhisperClient.get_quota`. `Quota.remaining` is the smaller of the hourly and daily counts, or unlimited.
- **Spent quota**: `remaining <= 0` raises `WhisperQuotaError` with `the <daily|hourly> request quota of the Whisper API key is spent; it resets at <time>`. The work item fails and no lookup runs.
- **Rejected key**: a `WhisperAuthError` at the quota read is raised.
- **Quota unreadable** (any other client error): logged as a warning. The run goes on and the API enforces the limit.
- **Low quota**: `rows()` skips a charged lookup once the number charged equals `remaining`. Skipped lookups are logged and named in the status line. Callers ask in order of importance, so the least important are skipped.
- **Stopped**: a rejected key, a spent quota mid-run, or two consecutive transport failures set the run to stopped. The remaining lookups are skipped and the line says `stopped early: <reason>`.
- **Long wait**: a `Retry-After` above 60 seconds is not waited for, on any status. On a 429 it raises `WhisperQuotaError`. On a 5xx (503 included) it raises `WhisperTransportError`, which counts toward the outage rule.
- **Server could not look**: an empty answer with an advisory whose `kind` or `coverage` ends in `-unavailable`, `-not-ready`, `-not-hosted` or `-unattached` raises `WhisperQueryError`. The lookup is recorded as failed and named in the status line. It is not read as "no data".
- **Not in plan**: a `WhisperEntitlementError`, or WHOIS contacts when the quota says `contactData` is false (that lookup is then not sent), records `not in the key's plan: <lookup>`. The rest continues.
- **One lookup fails**: other client errors record `failed: <lookup>` and the run continues.
- **Nothing answered**: `finish()` raises the last error when no lookup answered, so a rejected key or a complete outage fails the work item. It is never reported as "No Whisper data".
- **Status suffix**: `status_suffix()` adds `; stopped early: <reason>` when the run stopped, then the lookups that did not run (`; not run: a, b` after a stop, `; skipped to stay within quota: a, b` for a low quota), then `; failed: ...`, then `; not in the key's plan: ...`. Example: `; stopped early: <reason>; not run: a, b; failed: c`.

---

## Feature: Domain-Name Enrichment
<!-- source: src/connector/enrichment.py (_enrich_domain, _link_facts, _link_pivots, _link_web), src/connector/queries.py; verified: read; tests/test_connector.py, tests/test_queries.py; date: 2026-12-22 -->

### Specification: Facts, Pivots and Web Links

- **Trigger**: `enrich` for a `Domain-Name` seed, after the seed lookup (`whisper.context` plus the seed's own properties).
- **Third parties**: Whisper graph API: `domain_outbound_query`, `domain_inbound_query`, `domain_contacts_query`, the catalog procedures, `domain_links_query` per direction, `pivot_count_query` when needed, `variants_query`.
- **Effect**: SCOs and SDOs for the neighbours, a `related-to` or `resolves-to` relationship per neighbour with a stable description, and the Notes in the following features.

**Behaviour details**

- **Graph spelling**: `queries.graph_name` lowercases the name, drops a trailing dot and, for a non-ASCII name, encodes it with `idna` (`münchen.de` is looked up as `xn--mnchen-3ya.de`). A name that cannot be encoded is sent as is and finds nothing. The seed node keeps the observable's own spelling, so its STIX ID matches the observable.
- **Facts** (50 per edge type): the domain's own records. The description names the kind:

  | Edge | Description | Relationship |
  |---|---|---|
  | `RESOLVES_TO` to an IPv4 | `a-record` | `resolves-to` |
  | `RESOLVES_TO` to an IPv6 | `aaaa-record` | `resolves-to` |
  | `ALIAS_OF` | `cname` | `related-to` |
  | `HAS_REGISTRAR` | `registrar` | `related-to` |
  | `PREV_REGISTRAR` | `previous-registrar` | `related-to` |
  | inbound `NAMESERVER_FOR` | `name-server` | `related-to` |
  | inbound `MAIL_FOR` | `mx-server` | `related-to` |
  | `REGISTERED_BY` | `registered-by` | `related-to` |
  | `HAS_EMAIL` | `whois-email` | `related-to` |

- **Pivots** (25 shown per category): domains reachable from the seed. Outbound `NAMESERVER_FOR` is `nameserver-for-domain`, outbound `MAIL_FOR` is `mail-server-for-domain`, inbound `CHILD_OF` is `subdomain`, inbound `ALIAS_OF` is `cname-pointing-to-seed`. All are `related-to`.
- **Web links** (25 per direction): `links-to-outbound` goes seed to neighbour. `links-to-inbound` goes neighbour to seed.
- **Order matters**: the first description for a pair wins (`Enrichment.link`). Facts are linked before pivots, and `registrar` before `previous-registrar`, so a registrar that is both current and past keeps `registrar`.
- **One lookup fails**: its rows are absent, the line says `failed: <lookup>`, and the others still run. WHOIS contacts that the plan lacks are named as `not in the key's plan`.
- **Email** rows become `email-addr` SCOs. Phone rows have no node and feed the WHOIS phone Note.

---

## Feature: IP Address Enrichment
<!-- source: src/connector/enrichment.py (_enrich_ip, _add_network_context), src/connector/queries.py; verified: read; tests/test_connector.py, tests/test_queries.py; date: 2026-12-22 -->

### Specification: Hostnames, Location, Announcing Networks, Reverse DNS

- **Trigger**: `enrich` for `IPv4-Addr` or `IPv6-Addr`.
- **Third parties**: Whisper graph API: `ip_neighbours_query`, `ip_network_query`, `ip_static_prefix_query`, `ip_reverse_dns_query`, the catalog procedures, and `dns_history_query` (not charged).
- **Effect**: neighbours and relationships plus the Notes in the following features.

**Behaviour details**

- **Neighbours** (50 per edge type): `RESOLVES_TO`, `SPF_IP`, `LOCATED_IN`, `HAS_COUNTRY`. A hostname that resolves to the IP gets `resolves-to` with the hostname as source. Other edges are `related-to` with the graph edge name as description. Cities are read from `displayName` again.
- **Announcing networks**: `ip_network_query` follows `ANNOUNCED_BY` to the announced prefix and `ROUTES` to the AS, up to 10 networks (more than one is normal for anycast). Each AS becomes an `autonomous-system` SCO, linked `related-to` with description `ANNOUNCED_BY`. The prefix details go in the network context Note.
- **Registered prefix**: a lookup of its own (`BELONGS_TO`). If it fails, the announcing networks still ship.
- **Reverse DNS**: `HAS_PTR` names, 50 per type, `related-to` with description `HAS_PTR`. It is its own lookup because the graph refuses `HAS_PTR` mixed with other edge types.

---

## Feature: Autonomous-System Enrichment
<!-- source: src/connector/enrichment.py (_enrich_asn), src/connector/queries.py; verified: read; tests/test_connector.py; date: 2026-12-22 -->

### Specification: AS Profile and Neighbours

- **Trigger**: `enrich` for `Autonomous-System`.
- **Third parties**: Whisper graph API: the AS property read in `seed_query`, `asn_neighbours_query`, `whisper.assess`, `whisper.explain`. `whisper.context` does not accept an AS number, so the seed is a plain property read.
- **Effect**: neighbours (`HAS_COUNTRY`, `BGP_NEIGHBOR`, `SHARES_OPERATOR_WITH`, 50 per edge type, `related-to` with the edge name as description), the `Whisper network profile` Note, and the catalog assessment Note. The seed node carries the operator name when the graph has one. An AS has no threat intelligence Note and no Indicator.

---

## Feature: Threat Intelligence Note, Indicators & Intrusion Sets
<!-- source: src/connector/notes.py (threat_evidence), src/connector/converter_to_stix.py (is_flagged, build_indicator, build_attribution), src/connector/enrichment.py (_add_threat_context, Enrichment.close); verified: read; tests/test_notes.py, tests/test_converter_to_stix.py, tests/test_connector.py; date: 2026-12-22 -->

### Specification: The Verdict Note

- **Trigger**: IP and domain seeds. Data comes from the seed lookup (`whisper.context` columns `feeds`, `actors`, `techniques`, `truncated` and the node's verdict and threat flags).
- **Effect**: one Note, `Whisper threat intelligence`, the same for IPs and domains.

**Behaviour details**

- **Content**: the verdict (level, score, what the coverage means, whether it is strong enough to block on, a URL-scoped advisory), first and last listing time, threat categories, then four feed blocks kept apart because only the first is direct evidence against the indicator itself: threat feeds naming the seed, threat feeds naming a host that resolves to it (DNS-derived, which a public resolver collects by the dozen), threat feeds the graph did not classify (`Threat feeds that name it or a host that resolves to it (Whisper did not say which)`), and other lists that are not about threats. Then threat actors, up to 10 ATT&CK techniques, a line for categories Whisper holds more of, a line naming the parts of the threat context (feeds, actors, techniques) the server could not read, and the caveat that the verdict is supporting evidence, not proof. Feed blocks are capped at 25 entries each.
- **Coverage wording**: the verdict line uses the same wording as the catalog Note (`_COVERAGE_MEANING`): `known-clean` (a source assessed it and found it clean), `unassessed` (no source has assessed it, which is not the same as clean), `malicious-evidenced` (at least one source holds evidence against it), `ambiguous` (the evidence points both ways, so a person should decide), `listing-stopped` (it was listed before and no source lists it now).
- **Nothing to say**: no Note when the node has no threat level, no known feed, actor or technique, and no unreadable part.
- **No level**: a node without a level, or with `UNKNOWN`, prints no verdict line, never `UNKNOWN`.
- **Third-party text**: every value is folded onto one line and capped, so graph text cannot fake the Note's structure.

### Specification: Indicators

- **Trigger**: `Enrichment.close`, for the seed and every neighbour node of type IPv4, IPv6 or domain.
- **Effect**: an `Indicator` plus a `based-on` relationship from it to the observable.

**Behaviour details**

- **Created when** the verdict's coverage is `malicious-evidenced` and its level is at least `WHISPER_INDICATOR_MIN_LEVEL` (`LOW`, `MEDIUM` default, `HIGH`, `CRITICAL`). `known-clean` and `ambiguous` never create one, whatever the level. `OFF` creates none. A node with no level creates none.
- **Shape**: pattern `[ipv4-addr:value = '...']` (or `ipv6-addr`, `domain-name`), name the value, `x_opencti_score` 30, 50, 75 or 90 for `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, label `whisper:malicious-evidenced`, `valid_from` the last listing time (`threatLastSeen`) or now, and `x_opencti_main_observable_type`. The first listing date is in the description (`First listed on <date>.`). OpenCTI expires an Indicator a fixed time after `valid_from`, so counting from the first listing would let a value that has been listed for months arrive expired. `confidence` is not set, because OpenCTI derives it from the connector's user. The type is `malicious-activity` from score 75, else `anomalous-activity`. The engine's own score is not used, because it is open-ended.
- **ID**: `pycti.Indicator.generate_id(pattern)`. A re-enrichment updates it and it merges with an Indicator another connector made for the same value.
- **One label for every level**: an import only adds labels, so a level in the label would stay behind when the level changes. The score carries the level. `opencti_upsert_operations` could remove a label, but OpenCTI refuses the whole update to an account without the bypass right, and the default `Connectors` group does not have it.
- **No revocation**: a later enrichment that finds a lower verdict, or none, does not revoke or delete the Indicator. It expires through OpenCTI's own decay rules.

### Specification: Intrusion Sets

- **Trigger**: threat actors in the seed lookup's `actors` column.
- **Effect**: an `Intrusion Set` per distinct name with a `related-to` relationship from the seed, description `threat-actor-attribution`. The ID comes from `pycti.IntrusionSet.generate_id(name=...)`, which matches the MITRE ATT&CK connector's, and the object carries no author for the same reason. Techniques are not objects.

---

## Feature: Catalog Assessment Note
<!-- source: src/connector/catalog.py, src/connector/notes.py (catalog_assessment), src/connector/enrichment.py (_add_catalog_assessment); verified: read; tests/test_catalog.py, tests/test_notes.py, tests/test_connector.py; date: 2026-12-22 -->

### Specification: Catalog Procedures Folded Into One Note

- **Trigger**: every supported seed type. `procedures_for` picks `whisper.identify`, `whisper.assess` and `whisper.explain` for IPv4 and domains, `assess` and `explain` for IPv6 and AS (`identify` returns nothing for them).
- **Third parties**: one `CALL whisper.<procedure>(...)` per procedure, the seed inlined as a JSON-escaped literal.
- **Effect**: one Note, `Whisper graph catalog assessment`. Its footer lists every procedure that applies, not only those that answered, so the Note does not change when one fails for a moment, and a re-run updates it in place.

**Behaviour details**

- **Content**: an operator line (canonical name, category, roles, confidence), a posture line from `assess` (band, label, coverage and its meaning, evidence), and a score line from `explain` (level, score, coverage and its meaning, explanation). Then the procedure list, the catalog recipe links and the verdict caveat.
- **Levels** follow the [Whisper integration contract](https://www.whisper.security/docs/integrations/contract). `UNKNOWN` from `assess` or `explain` gives one identical line: `Not assessed (UNKNOWN): Whisper holds no data on this. That is not a clean result.` Every other level, `NONE` and `INFO` included, is written as received. The posture line also states the coverage and what it means: only `known-clean` means clean, `unassessed` does not. A level the graph did not return gives no line, and is never printed as `UNKNOWN`.
- **Nothing known**: no operator, no level lines: no Note.
- **One procedure fails**: the others still produce the Note. The failure is named on the status line.

---

## Feature: Profile, Context & Policy Notes
<!-- source: src/connector/notes.py, src/connector/enrichment.py; verified: read; tests/test_notes.py, tests/test_connector.py; date: 2026-12-22 -->

Each of these is one Note on the seed, with no SCO or relationship of its own. A Note is not created when it would be empty. Its ID depends on the seed and the abstract, so a re-enrichment updates it in place, and the body starts with the seed's value.

| Abstract | Seeds | Source lookup | Content |
|---|---|---|---|
| `Whisper domain profile` | domain | seed lookup | Company, registration and expiry dates, status, SPF, DMARC, DKIM and MTA-STS state, popularity rank. A control the graph has not looked at is omitted, not reported as missing. |
| `Whisper SPF policy` | domain | DNS records (the `SPF_*` edges) | Targets grouped by mechanism (`include`, `ip`, `a`, `mx`, `redirect`, `exists`), sorted and deduplicated. |
| `Whisper WHOIS phone contacts` | domain | WHOIS contacts | Distinct phone numbers, sorted. |
| `Whisper past DNS records` | domain, IP | `whisper.history.dns` or `whisper.history.dnsReverse` (not charged, 200 rows) | Records whose `current` is false, newest first, first 50, with dates. A note that load-balanced names rotate. |
| `Whisper domain variants` | domain | `whisper.variants` | Registered lookalikes, most similar first, with method and similarity, 50 shown. A caution that registration alone is no sign of abuse. There is no local variant generator. |
| `Whisper network context` | IP | announcing network and registered prefix | Announcing networks (AS, operator), announced prefix, anycast, MOAS, withdrawn, RPKI status, the prefix's threat level and score, and a registered prefix that differs from the announced one. |
| `Whisper network profile` | AS | seed lookup | Operator, registry, network type and scope, registration date, CAIDA AS rank, routed prefixes, announced IPv4 addresses, listed addresses with their share, highest threat level among its prefixes. |

A level the graph does not give prints no line in any of these notes.

---

## Feature: Capped Results Note
<!-- source: src/connector/queries.py (caps), src/connector/enrichment.py (_link_pivots, _link_web, Enrichment.overflow, close); verified: read; tests/test_connector.py, tests/test_queries.py; date: 2026-12-22 -->

### Specification: One Note for Every Capped Category

- **Caps**: `FACT_LIMIT` 50 per edge type (facts, IP neighbours, reverse DNS, AS neighbours), `HISTORY_LIMIT` 200 DNS history records, `PIVOT_CAP` 25 shown per domain pivot category, `LINKS_TO_CAP` 25 web links per direction, `NETWORK_LIMIT` 10 announcing networks. `LIMIT n PER TYPE(r)` applies each cap per edge type, so a large edge type cannot crowd out the others.
- **Effect**: one Note, `Whisper results not shown`, one line per category that was cut: `Whisper found <total> <phrase>; showing <shown>.`

**Behaviour details**

- **Pivots**: when more than 25 came back, the first 25 are linked. If the lookup itself was full (50), a count lookup (`pivot_count_query`) finds the real total. If the count fails, the line says `at least 50`.
- **Web links**: the total is the seed's own `webOutLinks` or `webInLinks`. A line is added when it exceeds 25.
- **Address and AS lookups at their cap** (50 rows of one edge type): `Whisper found at least 50 <phrase>; showing 50.` The edge types named are `RESOLVES_TO` (hostnames that resolve to the address), `SPF_IP` (domains whose SPF record names it), `HAS_PTR` (reverse DNS names), `BGP_NEIGHBOR` and `SHARES_OPERATOR_WITH` (networks).
- **A domain's own A and AAAA records** at 50: `Whisper found at least 50 addresses it resolves to; showing 50.`
- **DNS history** that fills its page (200 records): `Whisper holds more DNS history than the 200 records read.`
- **Other facts at 50** (registrar, location, WHOIS contacts and so on) are not named.
- **No category capped**: no Note.

---

## Feature: Dropped Non-RFC-1035 DNS Record Note
<!-- source: src/connector/result_parser.py (invalid_hostname, is_valid_domain_name), src/connector/enrichment.py (link_row, close), src/connector/notes.py (invalid_hostnames); verified: read; tests/test_result_parser.py, tests/test_connector.py; date: 2026-12-22 -->

### Specification: Report Names OpenCTI Would Reject

- **Trigger**: a neighbour row with label `HOSTNAME` whose name is not an IP address and fails RFC 1035/1123 (for example `_spf.example.com`, `_dmarc.example.com`). OpenCTI rejects these as `domain-name` observables.
- **Effect**: no SCO. The name is collected with its edge type (first seen wins) and listed in one Note, `Whisper dropped non-RFC-1035 DNS records`, on the seed.

**Behaviour details**

- **IP-shaped hostnames** are reclassified to an IP node and do not count as drops (a Whisper data quirk, for example `8.8.4.4` under `HOSTNAME`).
- **Valid punycode** hostnames are kept.
- **Nothing dropped**: no Note.

---

## Feature: Bundle Shipping & Status
<!-- source: src/connector/connector.py (_ship); verified: read; tests/test_connector.py; date: 2026-12-22 -->

### Specification: What Is Sent and What the Line Says

- **Trigger**: `_ship`, after `finish()`.
- **Effect**: `helper.stix2_create_bundle(bundle.objects)` then `helper.send_stix2_bundle(..., cleanup_inconsistent_bundle=True)`.

**Behaviour details**

- **Empty**: no edges and no extra objects returns `No Whisper data for <value>` plus the status suffix. Nothing is sent.
- **Shipped**: otherwise the bundle is built from the collected nodes (or the seed alone, when only Notes exist) and sent. Returns `Enriched <value> with N STIX objects` plus the status suffix. N includes the leading author Identity.
- **Mapping failure**: `StixMappingError` is logged with context and re-raised, so the work item fails.
- **Notes only**: a result with Notes but no relationships still ships.

---

## Feature: Whisper API Client
<!-- source: src/connector/whisper_client.py, src/connector/exceptions.py; verified: read; tests/test_whisper_client.py; date: 2026-12-22 -->

### Specification: Cypher over HTTPS with API-Key Auth

- **Trigger**: `WhisperClient.execute_cypher(query)`.
- **Third parties**: `POST {api_url}/api/query`, headers `X-API-Key`, `Content-Type`, `Accept`, `User-Agent: whisper-opencti/<version>`, `X-Whisper-Client`, `X-Whisper-Client-Version`, `X-Whisper-Read-Only: true`. Body `{"query": ..., "params": {}}`. Default timeout 30 seconds. The key is never logged.
- **State changes**: none (read-only Cypher).

**Behaviour details**

- **Success**: HTTP 200 with `columns`, `rows`, `statistics` becomes a frozen `CypherResult`.
- **401**: `WhisperAuthError`, not retried.
- **403**: `WhisperEntitlementError` when the problem reason ends in `not-entitled`, else `WhisperAuthError`.
- **200 with no rows** and a `not-entitled` advisory: `WhisperEntitlementError`. With an advisory whose `kind` or `coverage` ends in `-unavailable`, `-not-ready`, `-not-hosted` or `-unattached`: `WhisperQueryError` (`Whisper could not answer`). Either way an empty answer is never read as "no data exists".
- **429**: `WhisperQuotaError`, naming the daily or hourly limit and its reset time when the `x-dailylimit-*` or `x-ratelimit-*` headers show a spent limit, else the retry-after wait.
- **Other 4xx, non-JSON body, `success: false`, bad `rows` or `columns` shape**: `WhisperQueryError` (a 500-character body snippet).
- **5xx after retries, connection errors, timeouts**: `WhisperTransportError`.
- **A key a header cannot carry**: `WhisperAuthError` (`the API key holds characters that a request header cannot carry`). The message and the log do not quote the key.
- **Quota read**: `get_quota` runs `CALL whisper.quota()`. Counts that are not numbers (unlimited plans report a word) read as no limit.

### Specification: Retry with Backoff

- **Trigger**: 429, 500, 502, 503, 504 on a POST.
- **Behaviour**: urllib3 `Retry` (`_RateLimitLoggingRetry`) retries three times, backoff factor 0.5, honouring `Retry-After`. Each 429 is logged. A `Retry-After` above `MAX_RETRY_AFTER` (60 seconds) ends the retries at once, whatever the status. A 429 surfaces as `WhisperQuotaError`, a 5xx as `WhisperTransportError`. A request that recovers mid-retry returns normally. A run waits about three minutes at most on rate limits.

---

## Feature: Row → Node Translation
<!-- source: src/connector/result_parser.py; verified: read; tests/test_result_parser.py; date: 2026-12-22 -->

### Specification: One Row at a Time, Keyed by Type and Value

- **Trigger**: `translate_neighbour(row)` for each neighbour row (`rel`, `label`, `name`, `displayName`, `orgName` and the verdict columns).
- **Effect**: `{"id": "<stix type>:<value>", "type", "properties", "verdict"}`, or `None`. The same entity reached by two lookups is one node. Graph node ids are not used.

**Behaviour details**

- **Labels**: `IPV4`, `IPV6`, `HOSTNAME`, `ASN`, `EMAIL`, `COUNTRY`, `CITY`, `ORGANIZATION`, `REGISTRAR` map to `ipv4-addr`, `ipv6-addr`, `domain-name`, `autonomous-system`, `email-addr`, `location`, `location`, `identity`, `identity`. Any other label gives `None`.
- **AS**: the name must match `AS<digits>`. The number is the key, and `orgName` becomes the name. Otherwise the node is dropped with a warning.
- **Country**: the ISO code, uppercase. **City**: read from `displayName` as `City (district), CC`. The district is dropped so one city is one location. No readable name drops the node with a warning.
- **Registrar**: `iana:<id>` or `registrar:<name>` is resolved to a readable name through the vendored table.
- **IP-shaped hostname**: reclassified to `IPV4` or `IPV6`.
- **Invalid hostname**: not translated. See the dropped-names feature.
- **Verdict**: each node carries `verdictLevel`, `verdictScore`, `verdictCoverage` and `threatFirstSeen` for the Indicator rule.

---

## Feature: STIX Bundle Assembly
<!-- source: src/connector/converter_to_stix.py; verified: read; tests/test_converter_to_stix.py; date: 2026-12-22 -->

### Specification: Deterministic IDs, Author Identity, Self-Loop Guard

- **Trigger**: `build_bundle(nodes, edges, extra_objects)`.

**Behaviour details**

- **Author**: a non-empty bundle starts with the `Whisper` organization Identity (`pycti.Identity.generate_id`). SDOs, relationships and Notes carry `created_by_ref`. SCOs carry `x_opencti_created_by_ref`. Intrusion Sets carry no author.
- **IDs**: SCOs get the library's own IDs. SDOs, relationships, Notes, Indicators and Intrusion Sets use `pycti.*.generate_id`. A Note's ID is built from the seed and the abstract. A relationship's is built from its type and ends. Re-running an enrichment gives the same IDs.
- **Unmappable**: a node with no mapper or missing properties, an edge outside `ALLOWED_RELATIONSHIPS`, or an edge naming a node not in the bundle raises `StixMappingError`.
- **Case-insensitive names**: names that differ only in case (a registrar spelled two ways) map to one STIX ID. `build_bundle` keeps the first object for an ID, so the first relationship wins, and facts come before weaker relations.
- **Self-loop**: relationships whose ends resolve to the same STIX ID (a domain that is its own nameserver) are skipped with an info log, because OpenCTI rejects them.
- **Vocabulary**: only `resolves-to`, `related-to` and `based-on` are emitted. `ALLOWED_RELATIONSHIPS` also lists `communicates-with`, `attributed-to`, `uses`, `indicates`, `downloads`, `hosts`, which nothing emits. `based-on` is built outside that allowlist, in `build_indicator`.

---

## Feature: Connector Configuration
<!-- source: src/connector/settings.py; verified: read; tests/test_settings.py; date: 2026-12-23 -->

### Specification: `opencti:`, `connector:`, `whisper:` Blocks

- **Trigger**: `ConnectorSettings()` in `main()`, reading environment variables and an optional `config.yml` through connectors-sdk. Environment wins.

**Behaviour details**

- **Whisper block**: `api_url` and `api_key` (`SecretStr`) are required. Spaces and newlines around the key are ignored. `max_tlp` is deprecated: the SDK moves it to `connector.max_tlp` with a warning, or ignores it when that is set as well. `indicator_min_level` is one of `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, `OFF`, default `MEDIUM`, and any other value fails validation.
- **Connector block**: `scope` defaults to `IPv4-Addr,IPv6-Addr,Domain-Name,Autonomous-System`. `max_tlp` defaults to `TLP:AMBER+STRICT`, and any value that is not a TLP level fails validation. `type` is pinned to `INTERNAL_ENRICHMENT` by the SDK.
- **Missing required value**: `pydantic.ValidationError` at construction. The error does not print the rejected input, so keys and tokens stay out of the log. `main()` prints the traceback and exits `1`.

---

## Feature: Brand Protection Feed Import
<!-- source: src/feed_main.py, src/connector/brand_feed.py, src/connector/settings.py (BrandFeedSettings); verified: tests/test_brand_feed.py, end to end in OpenCTI 7.261215.0; date: 2026-12-23 -->

### Specification: Import Each Brand's Lookalikes

- **Trigger**: `python -m src.feed_main`, then every `CONNECTOR_DURATION_PERIOD` (default six hours).
- **Effect**: one work item per brand, with one bundle for the import and a second one when stored Indicators have to change. `GET /brands` lists the brands when `WHISPER_BRANDS` is empty, `GET /brands/{brand}/stix` returns the objects.

**Behaviour details**

- **Selection**: Indicators at or above `WHISPER_BRAND_MIN_SEVERITY` (`medium` default, or `high`) and what their relationships lead to. The bare domains the feed lists below medium are dropped.
- **IDs** come from the feed, so a second import updates the same objects.
- **Score**: 50, 75 or 90 for medium, high or critical. **Labels**: `whisper-brand:`, `whisper-severity:`, `whisper-type:`, `whisper-status:`. A severity or status label that no longer holds is removed with a patch in the next run.
- **`valid_from`** is the feed's `modified` time, because OpenCTI counts the expiry from it.
- **Dropped lookalikes**: an active Indicator with the brand's label that the feed no longer reports is revoked and labelled `whisper-status:closed`. One that also has a label starting with `whisper:`, from the enrichment connector, is left alone. A closed one the feed reports again is reactivated and loses the `closed` label. An Indicator an analyst revoked has no `closed` label and is not reactivated, but OpenCTI itself restarts it when its score changes.
- **Failures**: a brand that cannot be read becomes a failed work item with the reason. The others are still imported. A rejected key or a rate limit ends the loop. The run then raises, so `last_run` is not saved. Nothing is revoked for a brand that could not be read.
- **Key**: sent as `X-API-Key`, never logged.

---

## Feature: OpenCTI Startup Retry
<!-- source: src/connector/startup.py, src/main.py; verified: read; tests/test_main.py; date: 2026-12-22 -->

### Specification: Quiet Retry While OpenCTI Boots

- **Trigger**: container start, `main()` calls `_build_helper(settings.to_helper_config())`. On a fresh stack the connector can start before OpenCTI answers.
- **Effect**: repeated `OpenCTIConnectorHelper(config, playbook_compatible=True)` attempts. `playbook_compatible=True` is required by the v7 callback contract.

**Behaviour details**

- **Success**: up to `OPENCTI_STARTUP_MAX_RETRIES` attempts (default 120), `OPENCTI_STARTUP_RETRY_DELAY` seconds apart (default 5, about 10 minutes). Each `ValueError` containing `not reachable` is logged as one warning line and retried. The noisy pycti `api` logger is muted while waiting and restored after.
- **Misconfiguration**: a `ValueError` without `not reachable` (missing token or URL) is re-raised at once.
- **Budget spent**: the last `ValueError` is re-raised. `main` prints the traceback and exits `1`, so Docker shows `Exited (1)`.

---

## Open Questions

1. **`ALLOWED_RELATIONSHIPS` headroom.** Six allowed types are never emitted. Unverified whether that is forward provision or dead configuration.
2. **Custom relationship types.** Rejected by OpenCTI 7.261215.0 in a test (see the decision log in [architecture.md](architecture.md)). Recheck on a platform upgrade.
