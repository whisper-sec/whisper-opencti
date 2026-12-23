<!--
  Provenance convention: substantive sections carry, directly under their
  heading, an HTML comment of the form
    source: <file/command the claims came from>, verified: <how>, date: <YYYY-MM-DD>
  Keep the canonical top-level headings (## System Overview, ## Module Map,
  ## Layer & Boundary Rules, ## Data Flow, ## External Dependencies,
  ## Generated Artifacts, ## Decision Log) exactly as written: downstream
  tooling and reviewers locate content by these headings.
  Reference files and function names, not line numbers: line numbers go stale
  with every edit.
-->

# Architecture

How `whisper-opencti` is structured and why. For a new engineer or a reviewer of a non-trivial change. To run it, see [README.md](../README.md). For behaviour per feature, see [SPECIFICATIONS.md](SPECIFICATIONS.md). For the QA matrix, see [qa-handoff.md](qa-handoff.md).

## System Overview
<!-- source: __metadata__/connector_manifest.json, pyproject.toml, src/main.py, src/connector/settings.py, Dockerfile; verified: read; date: 2026-12-22 -->

`whisper-opencti` is an **OpenCTI internal-enrichment connector**: one long-lived Python 3.11+ process (shipped as a `python:3.12-alpine` container) that runs next to an OpenCTI platform. It is not a library or a plugin. The same image holds a second, optional connector: the Brand Protection feed import (external import, started with `python -m src.feed_main`, see [Brand Protection Feed Import](#brand-protection-feed-import)). The rest of this document is about enrichment. An analyst clicks **Enrich → Whisper** on an observable, or a playbook calls it. The connector takes the job off a RabbitMQ queue, asks the Whisper graph API for what it knows over HTTPS with Cypher, maps the answer to STIX 2.1, and sends a bundle back to OpenCTI.

```
   ┌──────────────────┐   enrichment job /    ┌──────────────────┐
   │  OpenCTI         │   STIX bundle         │  whisper-opencti │
   │  platform + worker│◀────────────────────▶│  connector       │
   │  (RabbitMQ, ES)  │   (pycti helper)      │                  │
   └──────────────────┘                       └────────┬─────────┘
                                                       │ HTTPS POST /api/query
                                                       │ X-API-Key
                                                       ▼
                                              ┌──────────────────┐
                                              │  Whisper graph   │
                                              │  API (Cypher)    │
                                              └──────────────────┘
```

Scope is four observable types: `IPv4-Addr`, `IPv6-Addr`, `Domain-Name`, `Autonomous-System` (`_DEFAULT_SCOPE` in `settings.py`). The connector keeps no store. All state lives in OpenCTI and in the Whisper API, and the work for one message is held in memory until the bundle is sent. Scale out by running more containers with distinct `CONNECTOR_ID`s.

Under the pycti v7 callback the worker hands over the observable, its STIX form and the bundle's objects in `data`, so the connector never reads the observable back. Writes go through the injected `OpenCTIConnectorHelper`. It never talks to OpenCTI's database.

Two external systems matter: OpenCTI (the host, trusted) and the Whisper API (a separate service with its own auth, plan and quota). Every error class in [exceptions.py](../src/connector/exceptions.py) is a failure mode at the Whisper boundary, except `StixMappingError` and `WhisperTlpError`.

Two compose flavours sit on [`docker-compose.base.yml`](../docker-compose.base.yml): `docker-compose.dev.yml` builds the connector from source, `docker-compose.qa.yml` pulls the published image. [`docker-compose.yml`](../docker-compose.yml) is a connector-only snippet for an existing OpenCTI. The `Dockerfile` is single-stage `python:3.12-alpine`, runs as a non-root user and starts `python -m src.main` directly. How the tests are organized is in [TESTING.md](TESTING.md).

## Module Map
<!-- source: src/ tree, module docstrings, tools/gen_iana_registrars.py; verified: read each module; date: 2026-12-22 -->

| Module | Responsibility | Entry points |
|---|---|---|
| [`src/main.py`](../src/main.py) | Process entry. Builds `ConnectorSettings` and `OpenCTIConnectorHelper` (retrying while OpenCTI boots), runs `WhisperConnector`. Any startup failure exits `1`. | `python -m src.main` (Dockerfile `ENTRYPOINT`) |
| [`src/feed_main.py`](../src/feed_main.py) | Process entry of the feed import. Builds `BrandFeedSettings` and runs the SDK's `ExternalImportConnector` with `BrandFeedProcessor`. | `python -m src.feed_main` |
| [`startup.py`](../src/connector/startup.py) | `when_reachable`: retries an action while OpenCTI boots. Both entry points use it. | `when_reachable` |
| [`brand_feed.py`](../src/connector/brand_feed.py) | The feed import: reads the Brand Protection API, selects by severity, adds score and labels, revokes what the feed dropped, reports failed brands. | `BrandFeedProcessor`, `BrandFeedClient`, `select_objects` |
| [`connector.py`](../src/connector/connector.py) | The OpenCTI side only: the callback, the TLP and scope guards, the playbook bundle (`_merge`, `_nothing_added`), bundle send, status line. | `WhisperConnector._process_message` |
| [`enrichment.py`](../src/connector/enrichment.py) | Collects what the graph knows about one seed, per entity type, in order of importance. Returns an `Enrichment` (nodes, edges, extra STIX objects). | `enrich`, `Enrichment` |
| [`lookups.py`](../src/connector/lookups.py) | `LookupRun`: runs the lookups of one enrichment inside the key's quota. Reads the quota first, skips or stops when it runs short, records what failed or is not in the plan, writes the status suffix. | `LookupRun` |
| [`queries.py`](../src/connector/queries.py) | The Cypher queries. Each returns named columns, never whole nodes. Holds the per-edge-type caps. | `seed_query`, `domain_*_query`, `ip_*_query`, `asn_neighbours_query`, `dns_history_query`, `variants_query`, `graph_name` |
| [`catalog.py`](../src/connector/catalog.py) | The canonical catalog procedures (`whisper.identify`, `whisper.assess`, `whisper.explain`): which apply per type and their Cypher. | `get_canonical_enrichment_queries`, `procedures_for` |
| [`result_parser.py`](../src/connector/result_parser.py) | Translates one row at a time into a node keyed by STIX type and value. Reclassifies IP-shaped hostnames, rejects names OpenCTI would refuse, parses AS numbers and city names. Pure. | `translate_neighbour`, `make_node`, `invalid_hostname`, `parse_asn` |
| [`notes.py`](../src/connector/notes.py) | Renders the text of every Note. Folds third-party values onto one line and caps them. Pure. | `threat_evidence`, `catalog_assessment`, `domain_profile`, `network_context`, ... |
| [`converter_to_stix.py`](../src/connector/converter_to_stix.py) | Nodes and edges to a `stix2.Bundle`. Also builds Notes, Indicators and Intrusion Sets. Deterministic IDs through `pycti.*.generate_id`. | `build_bundle`, `build_note`, `build_indicator`, `build_attribution`, `is_flagged` |
| [`whisper_client.py`](../src/connector/whisper_client.py) | The only network I/O against Whisper. Retry policy, `X-API-Key` auth, quota read, HTTP-to-exception mapping. | `WhisperClient.execute_cypher`, `WhisperClient.get_quota`, `Quota`, `CypherResult` |
| [`settings.py`](../src/connector/settings.py) | Typed config on connectors-sdk `BaseConnectorSettings`: `opencti:`, `connector:`, `whisper:` blocks. | `ConnectorSettings`, `WhisperConfig`, `BrandFeedSettings` |
| [`exceptions.py`](../src/connector/exceptions.py) | The error taxonomy (below). | exception classes |
| [`iana_registrars.py`](../src/connector/iana_registrars.py) | **Generated** table of IANA registrar IDs to names, so `iana:<id>` registrars become readable Identities. See Generated Artifacts. | `resolve_registrar_name` |
| [`shared/pylint_plugins/check_stix_plugin/`](../shared/pylint_plugins/check_stix_plugin/) | Vendored upstream pylint plugin that fails the build on a non-deterministic STIX ID. Lint-time only. | `make lint` |
| [`tools/gen_iana_registrars.py`](../tools/gen_iana_registrars.py) | Generator for `iana_registrars.py`. Dev-time only. | see Generated Artifacts |
| [`tests/integration/smoke.py`](../tests/integration/smoke.py) | Live smoke test: runs every production query once. Not collected by pytest. | `python -m tests.integration.smoke` |

`src/connector/__init__.py` re-exports only `WhisperConnector`.

### Errors

```
Exception
├── WhisperClientError            base, caught by LookupRun
│   ├── WhisperAuthError          401, or 403 for a reason other than the plan
│   ├── WhisperEntitlementError   the plan lacks the data (403 not-entitled, or 200 with no rows and an advisory)
│   ├── WhisperTransportError     5xx, network, timeout after retries
│   │   └── WhisperQuotaError     quota spent, or a 429 with a Retry-After above 60 s
│   └── WhisperQueryError         other 4xx, bad body, or an empty answer with an advisory saying the server could not look
├── StixMappingError              a node or edge cannot become STIX
└── WhisperTlpError               marking above connector.max_tlp; reported as the status, no Whisper call
```

A raised exception marks the OpenCTI work item as failed. A returned string marks it succeeded with a message. That is why each branch returns a precise sentence.

## Data Flow
<!-- source: src/connector/connector.py, enrichment.py, lookups.py, whisper_client.py; verified: read; date: 2026-12-23 -->

```
OpenCTI worker ── v7 payload ──▶ pycti listener ──▶ WhisperConnector._process_message
  TLP guard   ── above max_tlp ──▶ return message, no Whisper call
  scope guard ── out of scope ──▶ real-time: "not supported"; playbook: forward bundle unchanged
  _enrich_observable
    LookupRun.start()       whisper.quota(); spent quota or rejected key raises
    enrich(run, ...)        lookups in order of importance, each through run.rows()
        result_parser       one row ─▶ one node
        notes               text of each Note
    Enrichment.close()      overflow Note, dropped-names Note, Indicators
    LookupRun.finish()      logs skipped lookups; raises if nothing answered
  _ship                     build_bundle ─▶ send_stix2_bundle ─▶ status line
```

**Guards.** `_extract_and_check_markings` checks every TLP marking against `connector.max_tlp` with the SDK's `InternalEnrichmentConnector.is_entity_tlp_allowed`. `_is_entity_in_scope` checks the type against `queries.supported_entity_types`. For an out-of-scope type, a real-time request (`event_type` set) gets a "not supported" message. A playbook hop gets `data["stix_objects"]` back unchanged, which `playbook_compatible=True` requires.

**Seed value.** An AS seed is looked up as `AS<number>` from the observable's `number`, because OpenCTI shows the AS by name. `queries.graph_name` writes a hostname lowercase and, when it is not ASCII, encoded with `idna` (`münchen.de` becomes `xn--mnchen-3ya.de`), and compresses IPv6 addresses. The seed node keeps OpenCTI's own spelling so its STIX ID matches the observable.

**Lookups.** `enrich` always starts with the seed lookup (`whisper.context` plus a property read, or a property read for an AS). It then runs the type-specific lookups. The order is the order of importance, so a key short on quota loses the last ones first. Request counts per seed type are in the README under "Requests and Quota".

**Quota.** `LookupRun` implements these rules. All are in `lookups.py` and `whisper_client.py`:

- The quota is read first and not charged. If it cannot be read, the run goes on and the API enforces the limit.
- A lookup is skipped when the number already charged reaches the remaining quota. `charged=False` marks the DNS history lookup, which the API does not count. `contact_data=True` marks WHOIS contacts, which are not sent when the plan is known to lack them.
- A rejected key or a spent quota stops the run. Two transport failures in a row stop it too, because the client has already retried each one.
- A `Retry-After` above 60 seconds is not waited for, on any status. A 429 raises `WhisperQuotaError`. A 5xx raises `WhisperTransportError`, which counts as an outage.
- An empty answer with an advisory whose kind or coverage ends in `-unavailable`, `-not-ready`, `-not-hosted` or `-unattached` raises `WhisperQueryError`: the lookup failed, and "no data" would be wrong.
- A lookup outside the plan is recorded as `not in the key's plan`. The other lookups continue.
- At the end, `finish` raises the last error if no lookup answered. A failed run therefore fails the work item and never reads "No Whisper data".
- `status_suffix` names what stopped the run, the lookups that did not run, what failed and what is not in the plan, and goes on the status line.

**Translation.** `translate_neighbour` maps a row's `label` and `name` to a node with id `<stix type>:<value>`. Graph node ids are not used, because they differ between servers and releases. A hostname that is an IP address is reclassified to an IP node. A hostname that fails RFC 1035 is not shipped. It is collected and listed in a Note. A city is read from `displayName` and its district is left out so one city is one OpenCTI location.

**Linking.** `Enrichment.link` relates the seed and a node. The first description for a pair wins, so the order of calls in `enrichment.py` matters: a current registrar comes before a previous one, and facts come before pivots. A node equal to the seed is skipped, and `build_bundle` skips any relationship whose ends resolve to the same STIX ID, because OpenCTI rejects those.

**Flags.** `Enrichment.close` adds a `Whisper results not shown` Note for every capped category and a dropped-names Note, and creates an Indicator for each seed or neighbour that `is_flagged` accepts.

**Bundle.** `build_bundle` maps nodes, then edges, then appends the extra objects, keeps the first object for each STIX ID (names that differ only in case, such as a registrar spelled two ways, are one object and the first relationship wins) and puts the `Whisper` author `Identity` first. The status line is `Enriched <value> with N STIX objects`, and N includes the author. A result with no edges and no extra objects reads `No Whisper data for <value>`. Both lines can carry the suffix from `LookupRun`.

**Playbooks.** A playbook step only sees what the connector sends, so the received bundle always goes on. With Whisper data, `_merge` puts the received objects first and the received version of an object wins over Whisper's (the seed, for example), which fills in what it lacks. With no data, a TLP refusal or a missing value, `_nothing_added` sends the received bundle back unchanged on a playbook hop, and nothing on a real-time click.

## Brand Protection Feed Import
<!-- source: src/feed_main.py, src/connector/brand_feed.py; verified: read, end to end in OpenCTI 7.261215.0; date: 2026-12-23 -->

A separate process from the same image. The connectors-sdk's `ExternalImportConnector` provides the schedule, the state and the work items. `BrandFeedProcessor` provides `collect` (read each brand's STIX bundle) and `transform` (select, score, label).

- **Why a second entry point**: the upstream linter requires the connector type to be fixed in code, and enrichment and external import are different types. Both need their own `CONNECTOR_ID`.
- **Changes to stored Indicators need a patch**: OpenCTI ignores `revoked` on a re-imported Indicator whose score did not change, and an import only adds labels. The run therefore sends `opencti_operation: patch` objects, in a bundle of their own: of two entries for one Indicator in a bundle, pycti sends only the last.
- **No `opencti_upsert_operations`**: OpenCTI refuses an update that carries them to an account without the bypass right, which the default `Connectors` group does not have.
- **Finding what an earlier run imported**: by the brand's label, looked up through the OpenCTI API. The label `whisper-status:closed` tells an Indicator this import revoked from one an analyst revoked.
- **Failures**: the SDK opens a work item only when it sends something, so the processor opens a failed one itself for a brand it could not read.

## Layer & Boundary Rules
<!-- source: import statements in src/connector/*.py, shared/pylint_plugins/; verified: read imports; date: 2026-12-22 -->

- **Pure modules do no I/O.** `queries.py`, `result_parser.py`, `notes.py`, `catalog.py` and `converter_to_stix.py` do not call the network or OpenCTI. Only `whisper_client.py` talks to Whisper, and only `connector.py` talks to OpenCTI, through `helper`.
- **Imports flow one way.** `connector.py` imports `enrichment`, `lookups`, `converter_to_stix`, `whisper_client`, `settings` and `exceptions`. `enrichment.py` imports `lookups`, `queries`, `notes`, `catalog`, `result_parser` and `converter_to_stix`. `lookups.py` imports the client and exceptions. Nothing imports `connector.py` or `main.py`.
- **Every Whisper request goes through `LookupRun.rows`** (except the quota read, which `LookupRun.start` makes). That is where quota accounting, skipping and failure recording live. A lookup that bypasses it is invisible to the status line.
- **Cypher values are inlined.** The API takes no bound parameters, so `queries.py` and `catalog.py` write values as JSON-escaped string literals. Do not route user-controlled values into Cypher anywhere else.
- **Queries return named columns.** Do not return whole nodes. Node ids differ between servers and releases, and one is being removed.
- **Every capped edge type has its own cap** (`LIMIT n PER TYPE(r)`), so one large edge type cannot crowd out the others. Queries stay within two hops, the depth of a request without a plan.
- **STIX IDs are deterministic, and the build enforces it.** SCOs get library-derived IDs (never pass `id=`). SDOs, relationships and Notes use `pycti.*.generate_id`. The vendored pylint check `no_generated_id_stix` fails the build otherwise. Never add a custom UUID namespace.
- **A Note's ID depends on the seed and the abstract**, not on its text, so a re-enrichment updates it in place. The body starts with the seed's value so OpenCTI does not merge two seeds' Notes that have the same facts.
- **Config is centralized and injected.** All config comes through `ConnectorSettings`. The API key is a `SecretStr` and is never logged. Only `main.py` reads env vars of its own (the startup retry budget).

## External Dependencies
<!-- source: imports across src/, whisper_client.py, settings.py, .env.example, docker-compose.base.yml, src/requirements.txt, .github/workflows/; verified: read; date: 2026-12-22 -->

Auth is given as env var **names** only.

| Category | Service | Surface | Data crossing | Auth | Failure impact |
|---|---|---|---|---|---|
| Threat-intel graph API | Whisper graph API (`requests`) | [`whisper_client.py`](../src/connector/whisper_client.py): POST `<api_url>/api/query` | send: Cypher text with the observable's value inlined. recv: `CypherResult` (columns, rows, statistics, advisories) | `WHISPER_API_URL`, `WHISPER_API_KEY` (header `X-API-Key`) | Per lookup: recorded and named on the status line. Whole enrichment fails on a rejected key, a spent quota, or no answer at all. The connector still boots. |
| CTI platform | OpenCTI (`pycti.OpenCTIConnectorHelper`, `connectors-sdk`) | [`connector.py`](../src/connector/connector.py) through `helper`; config in [`settings.py`](../src/connector/settings.py) | send: STIX bundle, status string. recv: v7 enrichment payload | `OPENCTI_URL`, `OPENCTI_TOKEN`, `CONNECTOR_ID` | Startup: the helper checks OpenCTI on construction. `main.py` retries for about 10 minutes, then exits `1`. |
| STIX serialization | `stix2` | [`converter_to_stix.py`](../src/connector/converter_to_stix.py) | in-process | none | `StixMappingError` fails the work item. |
| Reference data (offline) | IANA registrar IDs | [`iana_registrars.py`](../src/connector/iana_registrars.py) | none at run time | none | Unknown IDs fall back to a readable form. |
| Live smoke test (CI only) | Whisper graph API | [`tests/integration/smoke.py`](../tests/integration/smoke.py), run by `integration.yml` | the production queries | repository secret `WHISPER_INTEGRATION_TEST_KEY` | Red weekly run. Not a gate on pull requests. |

The connector calls one external HTTP API at run time: Whisper. OpenCTI is reached only through `pycti` and `connectors-sdk`.

`connectors-sdk` is installed from a git requirement pinned to a commit (see `src/requirements.txt`), not PyPI and not `@master`. That commit pins the exact `pycti` version, so the two are bumped together. The daily run of `ci-tests-connectors.yml` is the drift check.

### Whisper client behaviour

- **Transport.** A `requests.Session` with a `urllib3.Retry` subclass (`_RateLimitLoggingRetry`). Three retries, backoff factor 0.5, on 429, 500, 502, 503 and 504. It logs each 429 retry. A `Retry-After` above `MAX_RETRY_AFTER` (60 seconds) ends the retries at once, on any status. A run therefore waits about three minutes at most on rate limits.
- **Identification.** Each request sends `User-Agent: whisper-opencti/<version>`, `X-Whisper-Client` and `X-Whisper-Client-Version`. Every query also sends `X-Whisper-Read-Only: true`, so the API refuses a procedure that writes.
- **Error mapping.** 401 and 403 raise `WhisperAuthError`, except a 403 whose reason ends in `not-entitled`, which raises `WhisperEntitlementError`. 429 raises `WhisperQuotaError`, naming the daily or hourly limit and its reset time when the response headers say so. 5xx after retries and network errors raise `WhisperTransportError`. Other 4xx, a non-JSON body, `success: false` and an unexpected `rows` or `columns` shape raise `WhisperQueryError`. An empty answer with a `not-entitled` advisory raises `WhisperEntitlementError`. One with an advisory ending in `-unavailable`, `-not-ready`, `-not-hosted` or `-unattached` raises `WhisperQueryError`. Neither is read as "no data exists". A key that a request header cannot carry raises `WhisperAuthError` with a message that does not quote the key.
- **Quota.** `get_quota` runs `CALL whisper.quota()` and returns a `Quota`. `remaining` is the smaller of the hourly and daily counts, or `None` for an unlimited plan.

## Generated Artifacts (never hand-edit)
<!-- source: tools/gen_iana_registrars.py, Dockerfile, .env.example, config.yml.sample, .github/workflows/release.yml; verified: read; date: 2026-12-22 -->

| Artifact | Generated by | Regenerate with |
|---|---|---|
| [`src/connector/iana_registrars.py`](../src/connector/iana_registrars.py) | [`tools/gen_iana_registrars.py`](../tools/gen_iana_registrars.py) from the IANA Registrar IDs CSV | `curl -s https://www.iana.org/assignments/registrar-ids/registrar-ids-1.csv \| python3 tools/gen_iana_registrars.py > src/connector/iana_registrars.py` |
| `.env` (local, gitignored) | Copied from [`.env.example`](../.env.example) | `cp .env.example .env`, then set `WHISPER_API_KEY` |
| `config.yml` (optional, gitignored) | Copied from [`config.yml.sample`](../config.yml.sample) | `cp config.yml.sample config.yml` |
| `ghcr.io/whisper-sec/whisper-opencti` image | [`release.yml`](../.github/workflows/release.yml) on a `v*` tag | Merge into `main` or push a `vX.Y.Z` tag. CI builds `linux/amd64,linux/arm64`. |

`.env` and `config.yml` carry keys and tokens. Never commit them. Only `.env.example` and `config.yml.sample` are tracked.

## Decision Log
<!-- source: module docstrings, commit messages, referenced issues; verified: read; date: 2026-12-22 -->

Newest first. Each entry records the decision, the reason, and what was rejected.

- **2026-12 (issues #32, #111, #115) - Collect per entity type, inside the key's quota.** `connector.py` was split: `enrichment.py` collects, `lookups.py` accounts for requests, `notes.py` renders text, `queries.py` returns named columns, `result_parser.py` translates one row at a time. Lookups merge to cut requests (a domain takes 10, not 28). The quota is read first, low quota skips the least important lookups, a long `Retry-After` is not waited for, and a missing plan feature is reported as such. Rejected: best-effort passes that swallowed every error, which turned a rejected key or an outage into "No Whisper data".
- **2026-12 (issue #32) - Indicators from the verdict, off by one setting.** A seed or neighbour IP or domain whose verdict has the coverage `malicious-evidenced` and a level at or above `WHISPER_INDICATOR_MIN_LEVEL` gets an Indicator with a pattern, score and a `based-on` link. `known-clean` and `ambiguous` never do, whatever the level, because public resolvers sit on many lists through the names that resolve to them. Rejected: passing the engine's score through (it is open-ended, and `40` would read as "40 out of 100").
- **2026-12 - Indicator `valid_from` is the last listing.** OpenCTI expires an Indicator a fixed time after `valid_from`, so counting from the first listing made long-listed values arrive expired. The first listing date is in the description, and `replace_label` removes an outdated `whisper:<level>` label on re-enrichment. An Indicator is not revoked when a later enrichment finds a lower verdict, because OpenCTI's own decay rules expire it. Rejected: revoking from the connector.
- **2026-12 - The playbook bundle always goes on.** A step that returns nothing loses the entity for the next step. With data, the received objects come first and the received seed wins (`_merge`). Without data, the received bundle goes back unchanged (`_nothing_added`). Rejected: sending only what Whisper added.
- **2026-12 - An empty answer is not always "no data".** An advisory that says the server could not look makes the lookup a failure that the status line names. Rejected: reading every zero-row answer as absence.
- **2026-12 - Threat actors become Intrusion Sets, techniques stay in the Note.** The Intrusion Set ID matches the one the MITRE ATT&CK connector makes, so the link joins the existing actor. Rejected: creating actors the graph names without that match.
- **2026-12 - Keep `related-to` with a description.** Tested against OpenCTI 7.261215.0: a custom `nameserver-for` type, the same with an extension definition, and `x-whisper-nameserver-for` were all rejected ("Only stix-core-relationship can be created through this method"). Rejected: custom relationship types.
- **2026-12 - Notes update in place.** A Note's ID comes from the seed and the abstract. Rejected: an ID from the text, which added a second Note whenever a count moved.
- **2026-12 - The TLP ceiling is the SDK's `CONNECTOR_MAX_TLP`.** The SDK added the setting to every enrichment connector, so a second one of our own was accepted next to it and only one was checked. `WHISPER_MAX_TLP` stays as a deprecated name that the SDK moves over. Rejected: reading both and taking the stricter, which differs from the copy in OpenCTI's repository.
- **2026-12 - One label for every level, no upsert operations.** Versions 1.2.0 and 1.2.1 put the level in the label and removed outdated ones with `opencti_upsert_operations`. OpenCTI refuses that to an account without the bypass right, so no Indicator could be updated by a normal connector account. Found because the tests ran with the admin token. Rejected: asking for the bypass right.
- **2026-12 - Weekly live smoke test.** Unit tests mock the API, so a renamed response key or a removed procedure shows up first in `integration.yml`. It uses a key of its own and only checks that response keys and values are present. Rejected: running it on every pull request (it spends quota and needs a secret).
- **2026-07 - Config on connectors-sdk `BaseConnectorSettings`.** Per upstream review, instead of a hand-rolled pydantic-settings model. `api_key` is a `SecretStr`.
- **2026-07 (issue #65) - pycti v7 callback contract.** `_process_message` receives the entity and bundle directly. Added the TLP and scope guards and `playbook_compatible=True` pass-through. Rejected: the read-then-enrich shape.
- **2026-07 (issue #61) - Vendor the IANA registrar table as generated code.** Rejected: a run-time lookup against IANA (a network dependency for static data).
- **connectors-sdk migration - IDs from `pycti.*.generate_id`; no custom UUID namespace.** The same helpers OpenCTI uses server-side, so enrichments dedupe. Enforced by the vendored pylint check. Rejected: any custom namespace, which would fork every SDO and relationship.
- **Foundational - Inline JSON-escaped Cypher literals.** The API has no request-body parameters. Rejected: bound parameters, which fail every query.
- **Foundational - Single-stage `python:3.12-alpine`, exec-form entrypoint, no shell shim.** The upstream Verified linter (VC402) forbids `entrypoint.sh`. Non-root UID 10001.
- **Foundational - Toolchain mirrors upstream `OpenCTI-Platform/connectors`.** isort, black, flake8 (`--ignore=E,W`), a narrow pylint check. Rejected: ruff or a full pylint sweep. Parity is the point; see [ci-cd-guide.md](ci-cd-guide.md). The versions here are the latest ones and can be ahead of upstream's; isort and black have to give the same result with both.
