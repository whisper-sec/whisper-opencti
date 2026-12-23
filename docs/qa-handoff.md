# QA hand-off - whisper-opencti MVP

Everything QA needs to start testing the connector. Read top-to-bottom on
first pass; bookmark the test matrix and severity guide for repeat reference.

## 1. Setup

### 1.1 Local environment

Follow the [local dev stack quickstart](../README.md#local-dev-stack)
in the project README. The short version:

```bash
make dev-up
```

Then drop a real `WHISPER_API_KEY` into [.env](../.env.example) (copy
`.env.example` first; the live file is gitignored) and `make dev-restart`.
Without a real key every enrichment fails with `WhisperAuthError`. The key
also needs quota: an enrichment spends up to 10 requests (see
[README](../README.md#requests-and-quota)).

### 1.2 Sanity check

Before running any test cases, confirm the green-path baseline works:

1. <http://localhost:8080> → log in as `admin@whisper.local` / `ChangeMe-dev-only`.
2. **Data → Ingestion → Connectors** → `Whisper` shows `Started`, scope
   `IPv4-Addr, IPv6-Addr, Domain-Name, Autonomous-System`.
3. **Data → Observations → Observables → Create**: `IPv4-Addr`, value
   `8.8.8.8`.
4. Click into the observable, **Enrichment** panel → **Whisper**.
5. Within a few seconds **Knowledge → Relationships** should populate.

If step 5 doesn't happen, check the connector's most recent work item under
**Data → Connectors → Whisper** - the status string from the callback is
recorded there.

## 2. Test data

Use these indicators for repeatable runs. The graph changes, so counts and
verdicts move week to week. Check shapes and types, not exact numbers.

Every row below gets a `Whisper graph catalog assessment` Note when the
catalog has an operator identity, a posture or a score for the seed.

| Entity type | Value | Expected outcome |
| --- | --- | --- |
| `IPv4-Addr` | `8.8.8.8` | `Location` objects (country, city), an `Autonomous-System` SCO (`AS15169`, `description="ANNOUNCED_BY"`), a `Whisper network context` Note (announced prefix, routing flags), a `Whisper past DNS records` Note when the graph holds history, and a `Whisper threat intelligence` Note when it has threat data on the address. Known-clean infrastructure gets no Indicator. |
| `IPv4-Addr` | `1.1.1.1` | `resolves-to` relationships from hostnames, `Location` objects, an `Autonomous-System` SCO (`AS13335`) with `description="ANNOUNCED_BY"`, and the network context Note. |
| `IPv6-Addr` | `2001:4860:4860::8888` | Country and city locations, an announcing `Autonomous-System` SCO, the network context Note. No `whisper.identify` line (IPv6 skips it). |
| `Domain-Name` | `dns.google` | DNS facts and pivots ([scenario 1](./scenarios/01-domain-dns-pivot.md)): `a-record` / `aaaa-record` as `resolves-to`, `name-server`, `mx-server`, `registrar` and the pivot descriptions as `related-to`. `Whisper domain profile`, `Whisper SPF policy` and catalog Notes. |
| `Domain-Name` | `malware-traffic-analysis.net` | Web-link relationships (`links-to-outbound`, `links-to-inbound`) and a `Whisper threat intelligence` Note ([scenario 3](./scenarios/03-threat-intel-pivot.md)). |
| `Domain-Name` | `this-should-never-exist-12345.invalid` | No data: status `No Whisper data for this-should-never-exist-12345.invalid`, no bundle sent. This is the reliable "no data" seed. There is no equivalent IPv4 address: Whisper has BGP and DNS coverage on the RFC 5737 ranges. |
| `Autonomous-System` | `AS15169` | Country and BGP-neighbour relationships, a `Whisper network profile` Note, the catalog assessment Note. |
| `Autonomous-System` | `AS13335` | As above. |
| `Url` (out of scope) | any value | Status `entity type 'Url' not supported by Whisper enrichment`. |
| `StixFile` (out of scope) | any value | Status `entity type 'StixFile' not supported by Whisper enrichment`. |

The three walk-throughs in [docs/scenarios/](./scenarios/) show the lookups and
the shape of the resulting bundle.

Every non-empty bundle leads with a `Whisper` author `Identity`
(organization), and every other object except Intrusion Sets is attributed to
it (SDOs, relationships and Notes via `created_by_ref`, SCOs via
`x_opencti_created_by_ref`). The `N` in `Enriched ... with N STIX objects`
includes that Identity.

## 3. Test case matrix

Cover each row at least once per release candidate. "Expected" gives both the
status string (visible in the OpenCTI work item) and the state in the UI.

| ID | Scenario | Steps | Expected |
| --- | --- | --- | --- |
| **TC-01** | Green-path IPv4 | Create `IPv4-Addr 8.8.8.8`, enrich | Status `Enriched 8.8.8.8 with N STIX objects`, with a suffix only if something was skipped. `Knowledge → Relationships` populated. |
| **TC-02** | Green-path Domain | Create `Domain-Name dns.google`, enrich | Status `Enriched dns.google ...`. |
| **TC-03** | Green-path IPv6 | Create `IPv6-Addr 2001:4860:4860::8888`, enrich | Status `Enriched ... with N STIX objects`. |
| **TC-04** | Unsupported scope | Create `Url`, enrich | The connector is not offered in the Enrichment menu (OpenCTI filters by `CONNECTOR_SCOPE`). |
| **TC-05** | Force unsupported via API | Trigger enrichment through the OpenCTI GraphQL API on a `Url` observable | Status `entity type 'Url' not supported by Whisper enrichment`. No bundle sent. |
| **TC-06** | No Whisper data | Create `Domain-Name this-should-never-exist-12345.invalid`, enrich | Status `No Whisper data for this-should-never-exist-12345.invalid`. No bundle, no new relationships. |
| **TC-07** | Empty value | Create an observable with a missing `value` (edge case through the API) | Status contains `no value to enrich`. |
| **TC-08** | Bad API key | Set `WHISPER_API_KEY=invalid`, restart, enrich any seed | Work item **Failed**. Logs show `WhisperAuthError`. The status is not `No Whisper data`. |
| **TC-09** | Whisper unreachable | Block `graph.whisper.security` at the firewall, enrich any seed | Work item **Failed** after retries. Logs show `WhisperTransportError`. The status is not `No Whisper data`. |
| **TC-10** | Re-enrich idempotency | Run TC-01 twice in a row | The same SCO IDs both times. Entities are updated, not duplicated. |
| **TC-11** | Mixed-label neighbours | Enrich `dns.google` | `PREFIX`, `RIR`, `TLD` neighbours are absent (no STIX object). `Location` objects appear for IPs; names OpenCTI rejects are in the dropped-records Note. |
| **TC-12** | Connector restart | `make dev-restart` during an enrichment | The connector re-registers cleanly. OpenCTI retries the in-flight work item. |
| **TC-13** | Green-path AS | Create `Autonomous-System AS15169`, enrich | Status `Enriched AS15169 with N STIX objects`. A `Whisper network profile` Note exists. |
| **TC-14** | Web links and cap | Enrich `Domain-Name google.com` | Relationships described `links-to-outbound` (seed to neighbour) and `links-to-inbound` (neighbour to seed). **Analyses → Notes** has `Whisper results not shown` naming the web links and subdomains that were cut, with real totals. |
| **TC-15** | Threat intel Note | Enrich `Domain-Name malware-traffic-analysis.net` | A `Whisper threat intelligence` Note with the verdict, first and last listing, and the feeds, grouped as direct, DNS-derived and non-threat. |
| **TC-16** | IP network context | Enrich `IPv4-Addr 8.8.8.8` | A `related-to` relationship to an `Autonomous-System` SCO with `description="ANNOUNCED_BY"`, and a `Whisper network context` Note with the announced prefix, routing flags and prefix threat level. |
| **TC-17** | Re-enrich Note update | Run TC-15 twice in a row | The same Note `standard_id` both times, and no second Note. A changed count updates the existing Note. |
| **TC-18** | TLP ceiling enforced | With the default `CONNECTOR_MAX_TLP=TLP:AMBER+STRICT`, create `IPv4-Addr 203.0.113.42` marked `TLP:RED`, enrich | Log `Refusing to enrich - TLP exceeds connector.max_tlp`. Status `observable TLP marking 'TLP:RED' exceeds connector.max_tlp=amber+strict`. No Whisper request, no bundle. |
| **TC-19** | TLP ceiling raised | Set `CONNECTOR_MAX_TLP=TLP:RED`, restart, re-enrich the TC-18 observable | Enrichment proceeds and the bundle ships. |
| **TC-20** | Playbook pass-through | In a playbook, route a `Url` observable through Whisper enrichment | The original `stix_objects` ship back unchanged. Status `playbook pass-through: forwarded N STIX object(s)`. No Whisper request. |
| **TC-21** | Indicator created | With the default `WHISPER_INDICATOR_MIN_LEVEL=MEDIUM`, enrich an IP or domain whose Whisper verdict has the coverage `malicious-evidenced` at `MEDIUM` or above | **Observations → Indicators** has an Indicator with a `[ipv4-addr:value = '...']` (or `ipv6-addr`, `domain-name`) pattern, label `whisper:malicious-evidenced`, score 50, 75 or 90 by level, `valid_from` at the last listing time (the first listing date is in the description), and a `based-on` relationship to the observable. Re-enrich after the level changed: only the current `whisper:<level>` label remains. |
| **TC-22** | No Indicator for clean infrastructure | Enrich `IPv4-Addr 8.8.8.8` | No Indicator, even if the address appears on some lists (`known-clean` and `ambiguous` verdicts never create one). |
| **TC-23** | Indicators off | Set `WHISPER_INDICATOR_MIN_LEVEL=OFF`, restart, re-enrich the TC-21 seed | No new Indicator. An invalid value (for example `SEVERE`) stops the connector at startup. |
| **TC-24** | Threat actor link | Enrich a seed whose threat context names an actor | An `Intrusion Set` with that name and a `related-to` relationship from the seed, description `threat-actor-attribution`. Techniques appear only in the Note. |
| **TC-25** | Spent quota | Use a key whose hourly or daily quota is spent, enrich any seed | Work item **Failed** with `the hourly request quota of the Whisper API key is spent; it resets at <time>` (or `daily`). No lookup was sent. |
| **TC-26** | Low quota | Use a key with fewer remaining requests than the seed needs (a domain needs up to 10), enrich a domain | The bundle ships. The status ends with `skipped to stay within quota: ...` naming the least important lookups. The connector log names them too. |
| **TC-27** | Plan without contact data | Use a key whose plan has no WHOIS contact data, enrich a domain | The bundle ships without `registered-by` and `whois-email` relationships and without the phone Note. The status ends with `not in the key's plan: WHOIS contacts`. |
| **TC-28** | Playbook with data | In a playbook, route an in-scope observable that Whisper knows through Whisper enrichment | The next step receives the objects it sent plus Whisper's. The seed is the version the playbook sent, with Whisper's properties filled in where it had none. |
| **TC-29** | Playbook with no data | In a playbook, route `Domain-Name this-should-never-exist-12345.invalid` (or an observable above the TLP ceiling) through Whisper enrichment | The next step still receives its own bundle unchanged. The status explains why (`No Whisper data for ...` or the TLP message). A real-time click on the same seed sends no bundle. |
| **TC-30** | Internationalized domain | Create `Domain-Name münchen.de`, enrich | The graph is queried as `xn--mnchen-3ya.de`. The seed keeps the spelling you created, and relationships attach to that observable. |

## 4. Known limitations / non-goals for the MVP

These are intentional gaps in this release. Please do not file bugs against
them.

1. **ATT&CK techniques are not STIX objects.** They appear only in the
   `Whisper threat intelligence` Note. Threat actors do become Intrusion
   Sets, and IPs and domains with a malicious-evidenced verdict at or above
   `WHISPER_INDICATOR_MIN_LEVEL` become Indicators.
2. **Fixed lookups, at most two hops.** Each seed type has a fixed set of
   lookups. Open-ended multi-hop traversal is out of scope.
3. **Results are capped** per edge type: 50 facts, 25 per pivot category, 25
   web links per direction. The `Whisper results not shown` Note names every
   category that was cut: pivots, web links, address and AS lookups at 50, a
   domain's own A and AAAA records at 50, and DNS history that filled its 200
   records. Other facts at 50 (registrars, locations, WHOIS contacts) are not
   named there.
4. **Some labels have no STIX object.** `PREFIX`, `RIR`, `TLD`, `PHONE`,
   `CATEGORY`, `FEED_SOURCE` produce no node. Prefixes, phones and feeds
   appear in Notes.
5. **`Url`, `StixFile` and `Email-Addr` are out of scope** as seeds. Email
   addresses appear in results as WHOIS contacts.
6. **IPs labelled `HOSTNAME`** (such as `8.8.4.4`) are a Whisper data quirk.
   The connector reclassifies them to IP observables. The source data is
   unchanged.
7. **Quota awareness covers one key only.** The connector reads its own key's
   quota before each enrichment. It does not coordinate with other consumers
   of the same key, so a quota can run out mid-run. Then the remaining
   lookups are named and the status says `stopped early: <reason>; not run: ...`.
8. **A `Retry-After` above 60 seconds is not waited for**, on any status. On
   a 429 it ends the enrichment as a spent quota. On a 5xx it counts as an
   outage.
9. **Custom STIX relationship types are not emitted.** OpenCTI 7.261215.0
   rejected `nameserver-for`, the same with an extension definition, and
   `x-whisper-nameserver-for`. The edge kind is in the relationship
   `description`.
10. **An Indicator is not revoked** when a later enrichment finds a lower
    verdict. It expires through OpenCTI's own decay rules.
11. **The live smoke test checks response keys, not data.** The weekly run
    (`integration.yml`) confirms every production query still returns the
    columns the connector reads. It does not replace this matrix.

## 5. Bug severity guide

When filing issues, use the `mvp` label and one of these severities. Open
issues at <https://github.com/whisper-sec/whisper-opencti/issues>.

| Severity | Definition | Example |
| --- | --- | --- |
| **S1 - critical** | Connector can't start, crashes on every enrichment, or corrupts data in OpenCTI. | Container crashloops on startup against valid config; every enrichment leaves the OpenCTI work item in a half-completed state. |
| **S2 - major** | Green-path enrichment fails for a supported entity type, or produces clearly wrong STIX. | TC-01 fails. Bundle has `source_ref` pointing at a nonexistent object. `resolves-to` direction reversed. |
| **S3 - minor** | A test case fails but a workaround exists; or behaviour is correct but logs are confusing. | TC-08 shows `WhisperAuthError` but the message is unclear. Connector logs at `info` are too chatty. |
| **S4 - cosmetic** | Doc typos, UI label mismatch, log line formatting. | README link broken. |

When filing, please include:

- The seed value(s) used.
- The connector's status string for the failing work item (visible in
  **Data → Connectors → Whisper**).
- A snippet of `make dev-logs --tail 100` from around the failing
  enrichment.
- For S1/S2: the OpenCTI version, the connector image SHA
  (`docker inspect whisper-sec/whisper-opencti:dev | jq -r '.[0].Id'`), and
  the Whisper API endpoint in use.

## 6. Sign-off

QA acceptance criteria for closing the milestone:

- [ ] TC-01 through TC-30 all pass on a fresh `make dev-up`.
- [ ] All three scenarios in [docs/scenarios/](./scenarios/) reproduce against
  the live Whisper graph (results will differ from the captured examples;
  shape and types should match).
- [ ] No outstanding S1 or S2 bugs.
- [ ] Open S3 / S4 bugs each have a follow-up ticket and an owner.
