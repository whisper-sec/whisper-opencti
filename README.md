# OpenCTI Whisper Connector

> **MVP** - first cut of the connector implementing the agreed spec under
> [milestone #1](https://github.com/whisper-sec/whisper-opencti/milestone/1).
> Production-ready for the supported entity types below. Multi-hop
> traversals and Url / file-hash scopes are out of scope for this iteration.

## Table of Contents

- [Introduction](#introduction)
- [Installation](#installation)
  - [Requirements](#requirements)
- [Configuration](#configuration)
  - [OpenCTI Configuration](#opencti-configuration)
  - [Base Connector Configuration](#base-connector-configuration)
  - [Whisper-Specific Configuration](#whisper-specific-configuration)
- [Deployment](#deployment)
  - [Local Dev Stack](#local-dev-stack)
  - [QA Stack - Validating a Published Image](#qa-stack---validating-a-published-image)
  - [Production / External Deployment](#production--external-deployment)
  - [Manual Deployment](#manual-deployment)
- [Usage](#usage)
- [Behavior](#behavior)
  - [Supported Entity Types](#supported-entity-types)
  - [Data Flow](#data-flow)
  - [Playbooks](#playbooks)
  - [Requests and Quota](#requests-and-quota)
  - [Enrichment Mapping](#enrichment-mapping)
  - [Generated STIX Objects](#generated-stix-objects)
  - [Indicators and Threat Actors](#indicators-and-threat-actors)
  - [Notes](#notes)
  - [Graph enrichment via the whisper.security catalog](#graph-enrichment-via-the-whispersecurity-catalog)
- [Brand Protection Feed Import](#brand-protection-feed-import)
  - [What Gets Imported](#what-gets-imported)
  - [When an Import Fails](#when-an-import-fails)
- [Debugging](#debugging)
- [Additional Information](#additional-information)
  - [Development](#development)
  - [Repository Layout](#repository-layout)
  - [Further Reading](#further-reading)
  - [Limitations](#limitations)
- [License](#license)

## Introduction

OpenCTI connector that enriches observables - IPv4, IPv6, domain names, and
Autonomous Systems - with relationship data from the
[Whisper graph](https://whisper.security).

When you click **Enrich → Whisper** on a supported observable in OpenCTI, the
connector reads the quota of your Whisper API key, runs a small set of
lookups against Whisper anchored on that observable's value, translates the
result into STIX 2.1 objects and relationships, and pushes the bundle back
into OpenCTI. A domain takes up to 10 lookups, an IPv4 address 8, an IPv6
address 7 and an AS number 4 (see [Requests and Quota](#requests-and-quota)).

Re-enrichment is idempotent. STIX SCOs use deterministic IDs derived from
their key properties, and Notes, Indicators and relationships get IDs from
`pycti`, so the same input produces the same IDs and OpenCTI updates what is
there.

Beyond relationships, the connector adds:

- analyst-visible STIX `Note` objects on the seed: threat intelligence,
  domain profile, past DNS records, network profile and context, SPF policy,
  WHOIS phone contacts, lookalike domains, the catalog assessment, results
  that were capped, and DNS names OpenCTI cannot store (see [Notes](#notes));
- a STIX `Indicator` for an IP address or domain whose Whisper verdict is at
  least `WHISPER_INDICATOR_MIN_LEVEL` (see
  [Indicators and Threat Actors](#indicators-and-threat-actors));
- an `Intrusion Set` for each threat actor the graph names for the seed.

## Installation

The connector is listed on the [Filigran XTM Hub](https://hub.filigran.io/en/cybersecurity-solutions/opencti-integrations/whisper).
There are two images:

| Image | Access | Use it for |
| --- | --- | --- |
| `opencti/connector-whisper` | Public on Docker Hub, no login. Published by Filigran with each OpenCTI release, so its tags are OpenCTI versions. | Any OpenCTI deployment. |
| `ghcr.io/whisper-sec/whisper-opencti` | Private. Needs a GitHub token with `read:packages` and access granted by Whisper. | Release candidates and releases from this repository, before they reach the public image. |

[Production / External Deployment](#production--external-deployment) has the
steps for both.

### Requirements

| Component | Version |
| --- | --- |
| OpenCTI platform | **7.261215.0** (verified). The platform and `pycti` are now released in lockstep on the same CalVer string - bumping one without the other will fail at connector registration time (mismatched GraphQL schema). |
| Python (image runtime) | 3.12 (alpine) |
| `pycti` | 7.261215.0 (pinned to match the platform version exactly) |
| `pydantic` | >=2.8.2, <3.0.0 |
| `stix2` | 3.0.1 |
| `validators` | 0.35.0 |
| `idna` | 3.22 |
| Docker Desktop or compatible engine | with at least 6 GB RAM available |
| `make` | for the dev / qa workflows |

If you upgrade OpenCTI to a new minor, bump `pycti` in
[src/requirements.txt](./src/requirements.txt) and the platform/worker image tags in
[docker-compose.dev.yml](./docker-compose.dev.yml) together - running
mismatched versions causes the connector to fail at registration time.

## Configuration

The connector reads its config from environment variables. The same keys are
also accepted in a mounted `config.yml` (see
[config.yml.sample](./config.yml.sample)).

### OpenCTI Configuration

| Env var | Required | Default | Description |
| --- | --- | --- | --- |
| `OPENCTI_URL` | yes | - | URL of your OpenCTI platform reachable from the connector container, e.g. `http://opencti:8080`. |
| `OPENCTI_TOKEN` | yes | - | Token of a dedicated OpenCTI user. The default `Connectors` group gives it every permission the connector needs. Don't use the admin token. |

### Base Connector Configuration

| Env var | Required | Default | Description |
| --- | --- | --- | --- |
| `CONNECTOR_ID` | yes | - | A unique UUIDv4 for this connector instance. Generate once with `uuidgen` and keep it stable across restarts. |
| `CONNECTOR_NAME` | no | `Whisper` | Display name in the OpenCTI UI. |
| `CONNECTOR_TYPE` | no | `INTERNAL_ENRICHMENT` | Do not change. The [Brand Protection feed import](#brand-protection-feed-import) has its own entry point and sets its own type. |
| `CONNECTOR_SCOPE` | no | `IPv4-Addr,IPv6-Addr,Domain-Name,Autonomous-System` | Which entity types this connector responds to. Adding types that the connector doesn't actually support (e.g. `Url`, `StixFile`) just produces "not supported" log lines. |
| `CONNECTOR_AUTO` | no | `false` | If `true`, OpenCTI automatically enriches every new in-scope observable. Leave `false` until you're confident about Whisper API quota. |
| `CONNECTOR_LOG_LEVEL` | no | `error` | One of `debug`, `info`, `warning`, `error`. |
| `CONNECTOR_MAX_TLP` | no | `TLP:AMBER+STRICT` | Highest TLP marking the connector will enrich. Observables marked above it are skipped with a `WhisperTlpError` status and never sent to Whisper. Allowed values: `TLP:WHITE`, `TLP:CLEAR`, `TLP:GREEN`, `TLP:AMBER`, `TLP:AMBER+STRICT`, `TLP:RED`. Any other value stops the connector at startup. |

`WHISPER_MAX_TLP` is the former name of `CONNECTOR_MAX_TLP`. It still works and
logs a warning. If both are set, `CONNECTOR_MAX_TLP` counts. Versions up to
v1.2.0 of the image from this repository, and public images before 7.261014.0,
only read `WHISPER_MAX_TLP`.

### Whisper-Specific Configuration

| Env var | Required | Default | Description |
| --- | --- | --- | --- |
| `WHISPER_API_URL` | yes | - | Base URL of the Whisper graph API, typically `https://graph.whisper.security`. The connector POSTs Cypher queries to `<api_url>/api/query`. |
| `WHISPER_API_KEY` | yes | - | Your Whisper API key. Sent in the `X-API-Key` header on every request. Never logged. Spaces and newlines around the key are ignored, so a key read from a secret file works. Use a dedicated key for this connector: create one on the [API keys page](https://console.whisper.security/api-keys). |
| `WHISPER_INDICATOR_MIN_LEVEL` | no | `MEDIUM` | Lowest Whisper verdict level that also creates an Indicator for an IP address or domain. One of `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, `OFF`. `OFF` creates none. A verdict with the coverage `known-clean` or `ambiguous` never gets one. See [Indicators and Threat Actors](#indicators-and-threat-actors). |

## Deployment

### Local Dev Stack

A single command brings up a stock OpenCTI instance, its dependencies, and the
connector wired together. Pinned to OpenCTI **7.261215.0**.

#### 1. Create your `.env` from the template

```bash
cp .env.example .env
$EDITOR .env                          # set WHISPER_API_KEY=<your-real-key>
```

[.env.example](./.env.example) is the **single source of truth** - committed,
with working dev defaults for every variable. `.env` is gitignored. The
Makefile reads `.env` only; without it the make targets exit with a hint.

The placeholder `WHISPER_API_KEY=dev-placeholder-key` in `.env.example` lets
the connector start and register with OpenCTI even before you set a real
key - but every enrichment call fails with `WhisperAuthError` until you
replace it with a real Whisper Security key in your `.env`.

#### 2. Bring up the stack

```bash
make dev-up        # build + start everything (~2-3 min on first run)
make dev-status    # check service state
make dev-logs      # tail logs across the stack
make dev-down      # stop containers (keeps data volumes)
make dev-clean     # stop and wipe volumes for a fresh start
```

OpenCTI is at <http://localhost:8080> (login from `.env`:
`admin@whisper.local` / `ChangeMe-dev-only` per the committed defaults -
**dev only, not for production**).

### QA Stack - Validating a Published Image

This is the path for QA validating a release candidate or stable release. The
QA stack pulls the published image from GHCR (rather than building from
source) and runs it against a full stock OpenCTI for end-to-end testing.

If you've already followed the dev quickstart above, you can re-use the same
`.env` - but each step below is also self-contained, so you can come here
cold.

#### Prerequisites

- Docker Desktop (or compatible engine) with at least **6 GB RAM** available, and `make`.
- A GitHub account with access to the `whisper-sec` org (the package is private).
- A real Whisper API key - request from Whisper Security.
- Outbound HTTPS network access from your host to `graph.whisper.security`.

#### 1. Create a GitHub PAT with `read:packages`

The image lives in a **private** GHCR package. You need a personal access
token that can read packages from the `whisper-sec` org.

Either form works:

| | URL | Required setting |
|---|---|---|
| **Classic PAT** (simpler) | https://github.com/settings/tokens/new | Scope: `read:packages` only |
| **Fine-grained PAT** (narrower) | https://github.com/settings/personal-access-tokens/new | Resource owner: `whisper-sec` · Repository access: only `whisper-opencti` · Permissions → Packages: Read |

**If `whisper-sec` enforces SSO**, after creating the token go back to the
tokens page, click **Configure SSO** next to your new token, and authorize
it for `whisper-sec`. Without this step `docker login` will fail with
`denied`.

#### 2. Authenticate Docker to GHCR

```bash
docker login ghcr.io
# Username: <your-github-username>      (your account name - not whisper-sec)
# Password: <paste your PAT>            (hidden as you paste - NOT your GitHub password)
```

Expected: `Login Succeeded`. The credential is saved to your local
Docker config (Keychain on macOS, `~/.docker/config.json` elsewhere).

#### 3. Set up your `.env`

```bash
cp .env.example .env
$EDITOR .env       # set WHISPER_API_KEY=<your-real-whisper-key>
```

The image version is controlled by `WHISPER_CONNECTOR_VERSION` in `.env`
(defaults to the current stable release). To validate a different release,
check the
**[releases page](https://github.com/whisper-sec/whisper-opencti/releases)**
for available tags and pick one:

- The entry tagged **Latest** is the current stable release (e.g. `v1.1.0`).
- Entries tagged **Pre-release** are release candidates (e.g. `v1.0.0-rc1`).

Edit `WHISPER_CONNECTOR_VERSION` to that tag, then re-run `make qa-up`.

#### 4. Bring up the QA stack

```bash
make qa-up
```

First-time startup takes 2–3 minutes while Elasticsearch initialises. Then
the stack runs at <http://localhost:8080>. Login from `.env`:
`admin@whisper.local` / `ChangeMe-dev-only`.

In another terminal:
```bash
make qa-status     # service health
make qa-logs       # tail logs across the stack
```

The QA stack uses Compose project name `whisper-opencti-qa`, so it can
coexist on disk with the dev stack - but they **cannot run simultaneously**
(both bind `OPENCTI_PORT`). Run `make dev-down` first if the dev stack is up.

#### 5. Stop and clean up

```bash
make qa-down       # stop containers, keep data volumes
make qa-clean      # stop and remove volumes (fresh state next time)
```

### Production / External Deployment

For an OpenCTI instance you already operate:

#### 1. Choose the image

**The public image** needs no login. Use the tag that matches your OpenCTI
version:

```bash
docker pull opencti/connector-whisper:7.261215.0
```

**The image from this repository** is private to the `whisper-sec` org. It
needs a GitHub personal access token with the `read:packages` scope:

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u <your-github-username> --password-stdin
docker pull ghcr.io/whisper-sec/whisper-opencti:<version>
```

| Tag | Use when |
| --- | --- |
| `vMAJOR.MINOR.PATCH` | Production - pin to a specific release. The entry tagged **Latest** on the [releases page](https://github.com/whisper-sec/whisper-opencti/releases). |
| `vMAJOR.MINOR.PATCH-rcN` | Release candidate. Entries tagged **Pre-release**. |
| `latest` | The most recent stable release. Only if you accept automatic updates on `docker pull`. |

To confirm what's running:

```bash
docker inspect ghcr.io/whisper-sec/whisper-opencti:<version> \
  | jq -r '.[0].Config.Labels."org.opencontainers.image.version"'
```

##### Verify the signature and SBOM

Releases after v1.1.0 are signed with [cosign](https://docs.sigstore.dev/)
and carry a signed CycloneDX SBOM. There is no key to fetch: the certificate
proves the image was built by this repository's release workflow.

```bash
IMAGE=ghcr.io/whisper-sec/whisper-opencti:<version>
WORKFLOW='^https://github.com/whisper-sec/whisper-opencti/\.github/workflows/release\.yml@refs/tags/v'

cosign verify "$IMAGE" \
  --certificate-identity-regexp "$WORKFLOW" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

cosign verify-attestation "$IMAGE" --type cyclonedx \
  --certificate-identity-regexp "$WORKFLOW" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  | jq -r '.payload | @base64d | fromjson | .predicate' > sbom.cdx.json
```

The same SBOM is attached to each GitHub release as `sbom.cdx.json`.

##### Build from source

If you need to build from source instead (customising the image, debugging),
the Dockerfile accepts a `VERSION` build arg that's baked into the
`org.opencontainers.image.version` label:

```bash
docker build --build-arg VERSION=0.1.0-custom -t whisper-opencti:custom .
```

#### 2. Drop the connector service into your existing compose

Paste the [`docker-compose.yml`](./docker-compose.yml) snippet into your
existing OpenCTI compose, update `image:` to the image and tag you chose,
and set the env vars per the [Configuration](#configuration) section above.
The connector container needs network access to your OpenCTI platform
service (default port 8080) and outbound HTTPS to Whisper.

### Manual Deployment

If you can't or don't want to use Docker, the connector is a plain Python
package - see [Development](#development) below for the local-venv install
flow.

## Usage

1. Open the OpenCTI UI and sign in.
2. **Data → Ingestion → Connectors** - confirm the `Whisper` connector is
   `Started` and the scope matches what you configured.
3. **Data → Observations → Observables → Create**: pick a supported entity
   type (e.g. `IPv4-Addr`, value `8.8.8.8`).
4. Open the observable detail page.
5. Click **Enrichment** in the right-hand panel; trigger **Whisper**.
6. Within a few seconds, the **Knowledge → Relationships** tab populates with
   the related domains / hostnames / IPs / AS / Location / Identity entities
   Whisper returned. **Analyses → Notes** populates with the analyst-visible
   Notes, and **Observations → Indicators** with any Indicator the verdict
   justified. The work item status line says what was skipped or missing.

See [docs/scenarios/](./docs/scenarios/) for three worked walk-throughs: the
lookups, what comes back, and the resulting STIX shapes.

## Behavior

### Supported Entity Types

| OpenCTI entity | Whisper anchor label |
| --- | --- |
| `IPv4-Addr` | `IPV4` |
| `IPv6-Addr` | `IPV6` |
| `Domain-Name` | `HOSTNAME` |
| `Autonomous-System` | `ASN` |

`Url`, `StixFile`, and `Email-Addr` are deliberately **not** in scope for the
MVP - Whisper has no direct label for URLs or file hashes, and email
enrichment isn't part of the v1 spec. See
[docs/qa-handoff.md](./docs/qa-handoff.md) for the full known-limitations
list.

### Data Flow

For each enrichment request the connector:

1. Receives the observable from OpenCTI, checks its TLP marking against
   `CONNECTOR_MAX_TLP` and its type against the supported list. A playbook step
   always gets its bundle back (see [Playbooks](#playbooks)).
2. Reads the key's quota with `whisper.quota()`. The read is not charged. A
   spent quota stops the enrichment with a message naming the limit and when
   it resets. A rejected key fails it.
3. Runs the lookups for the entity type, most important first, each as one
   Cypher request to `<WHISPER_API_URL>/api/query` with `X-API-Key`. Values are
   inlined as escaped string literals, because the API takes no bound
   parameters. Every lookup returns named columns, never whole nodes. A domain
   is looked up in the graph's own spelling: lowercase and encoded, so
   `münchen.de` becomes `xn--mnchen-3ya.de`. The observable keeps its spelling.
4. Translates each row on its own into a node keyed by its STIX type and value,
   so the same entity reached by two lookups is one object. Rows with no STIX
   equivalent are dropped; names OpenCTI would reject are collected for a Note.
5. Renders the Notes, creates Indicators and Intrusion Sets, and assembles one
   STIX 2.1 bundle led by the `Whisper` author `Identity`. Names that differ
   only in case (a registrar spelled two ways) become one object, and the
   first relationship wins.
6. Sends the bundle and returns the status line OpenCTI shows. The line names
   anything that was skipped, did not run, failed or is missing from the plan.

Retries: 429, 5xx and transport errors are retried three times with
exponential backoff. A `Retry-After` above 60 seconds is not waited for, on any
status, 503 included.

An empty answer is not always "no data". When the server says it could not
look (an advisory whose kind or coverage ends in `-unavailable`, `-not-ready`,
`-not-hosted` or `-unattached`), the lookup counts as failed and is named in the
status line. A plan without the data is reported as `not in the key's plan`.

### Playbooks

The bundle the connector received is always sent on, because the next step of a
playbook only sees what this connector sends.

- **With Whisper data**, the received objects come first and the received
  version of the seed wins. Whisper fills in what it lacks.
- **With no data, a TLP refusal or a missing value**, a playbook step gets its
  own bundle back unchanged. The status line still says why.
- **An out-of-scope type** in a playbook chain also gets its bundle back
  unchanged (`playbook pass-through: forwarded N STIX object(s)`).

A real-time request (an **Enrich** click) sends nothing in these cases.

See [docs/architecture.md](./docs/architecture.md) for the module map.

### Requests and Quota

Each lookup is one request against the key's quota. The quota read and the DNS
history lookup are not charged.

| Seed | Lookups | What they are |
| --- | --- | --- |
| `Domain-Name` | 10, plus up to 4 count lookups | Threat context, DNS records, nameservers, mail hosts and subdomains, WHOIS contacts, three catalog procedures, outbound and inbound web links, lookalikes. A web-link lookup is skipped when the graph reports no links in that direction. |
| `IPv4-Addr` | 8 | Threat context, hostnames and location, announcing network, registered prefix, reverse DNS, three catalog procedures. |
| `IPv6-Addr` | 7 | As IPv4, without the `whisper.identify` procedure. |
| `Autonomous-System` | 4 | AS profile, neighbours, `whisper.assess`, `whisper.explain`. |

A count lookup runs for a domain pivot category (nameserver-for, mail-server-for,
subdomains, CNAMEs to the domain) only when that category came back full, so
the Note can state the real total.

Limits per edge type: 50 facts, 25 per pivot category, 25 web links per
direction. Up to 10 announcing networks, 50 lookalikes and 50 past DNS records
are listed in their Notes. A DNS history lookup reads at most 200 records.

When the quota is short:

- **Low quota.** The connector skips the least important lookups, logs them
  and names them in the status line (`skipped to stay within quota: ...`).
- **Spent quota.** The enrichment stops before any lookup and says which limit
  is spent and when it resets. If the run stops early (a spent quota mid-run, a
  rejected key, or two outages in a row), the status line reads
  `stopped early: <reason>; not run: <lookups>`, followed by `failed: ...` when
  some lookups failed.
- **Long wait.** A `Retry-After` above 60 seconds is not waited for, on any
  status. On a 429 it counts as a spent quota. On a 5xx it counts as an outage.
- **Missing plan data.** A lookup the key's plan does not include, such as WHOIS
  contacts, is reported as `not in the key's plan` and the rest continues.
- **Rejected key or full outage.** The enrichment fails. It does not report
  "No Whisper data". After two outages in a row the remaining lookups are not
  tried.

### Enrichment Mapping

| Whisper label | STIX type |
| --- | --- |
| `IPV4` | `ipv4-addr` SCO |
| `IPV6` | `ipv6-addr` SCO |
| `HOSTNAME` (real domain) | `domain-name` SCO |
| `HOSTNAME` (IP-shaped - Whisper data quirk) | reclassified to `ipv4-addr` / `ipv6-addr` |
| `ASN` | `autonomous-system` SCO |
| `EMAIL` | `email-addr` SCO |
| `COUNTRY` | `Location` SDO (country) |
| `CITY` | `Location` SDO (city + country, district left out) |
| `ORGANIZATION` | `Identity` SDO (organization) |
| `REGISTRAR` | `Identity` SDO (organization) |
| Other (`FEED_SOURCE`, `PREFIX`, `RIR`, `TLD`, `PHONE`, `CATEGORY`, …) | no node; some surface in Notes |

`RESOLVES_TO` becomes STIX `resolves-to`, with the domain as source. Every
other edge becomes `related-to`. The relationship `description` says which
kind it is: `a-record`, `aaaa-record`, `cname`, `name-server`, `mx-server`,
`registrar`, `previous-registrar`, `registered-by`, `whois-email`,
`nameserver-for-domain`, `mail-server-for-domain`, `subdomain`,
`cname-pointing-to-seed`, `links-to-outbound`, `links-to-inbound`, or the
graph edge name (`ANNOUNCED_BY`, `HAS_PTR`, `HAS_COUNTRY`, ...) for IP and AS
seeds. The first description for a pair of entities wins.

Custom relationship types such as `nameserver-for` do not work: OpenCTI
7.261215.0 rejected a custom type, the same with an extension definition, and
an `x-whisper-` type, each with "Only stix-core-relationship can be created
through this method". So `related-to` with a description stays.

### Generated STIX Objects

Per enrichment the bundle ships:

- A `Whisper` author `Identity` SDO (organization) leading every non-empty
  bundle. All other objects except Intrusion Sets are attributed to it - SDOs,
  relationships, and Notes via `created_by_ref`, SCOs via the OpenCTI
  `x_opencti_created_by_ref` custom property
- SCOs for the seed + every mappable neighbour
- `related-to` and `resolves-to` relationships as described above
- Notes on the seed (see [Notes](#notes))
- `Indicator` SDOs and `based-on` relationships, and `Intrusion Set` SDOs with
  `related-to` relationships (see below)

### Indicators and Threat Actors

A seed or neighbour that is an IP address or a domain also gets a STIX
`Indicator` when its Whisper verdict has the coverage `malicious-evidenced`
and its level is at least `WHISPER_INDICATOR_MIN_LEVEL`:

| Verdict level | `x_opencti_score` |
| --- | --- |
| `LOW` | 30 |
| `MEDIUM` | 50 |
| `HIGH` | 75 |
| `CRITICAL` | 90 |

The Indicator has a STIX pattern (`[ipv4-addr:value = '...']`,
`[ipv6-addr:value = '...']` or `[domain-name:value = '...']`), the score
above, the label `whisper:malicious-evidenced`,
`valid_from` set to the last listing time (or now), and a `based-on`
relationship to the observable. OpenCTI expires an Indicator a fixed time after
`valid_from`. Counting from the first listing would let a value that has been
listed for months arrive expired. The first listing date is in the Indicator's
description. OpenCTI sets the confidence itself.

The ID comes from the pattern, so a re-enrichment updates the Indicator and it
merges with one another connector made for the same value. A changed level
changes the score. An Indicator is not revoked when a later enrichment finds a
lower verdict. It expires through OpenCTI's own decay rules.

Versions 1.2.0 and 1.2.1 put the level in the label (`whisper:<level>`). Later
versions leave such a label in place, so read the level from the score.

A verdict with the coverage `known-clean` or `ambiguous`
never creates an Indicator, whatever its level. Neither does a node with no
level. Set the variable to `OFF` to create none.

Threat actors the graph names for the seed become `Intrusion Set` objects with
a `related-to` relationship from the seed (description
`threat-actor-attribution`). The ID matches the one the MITRE ATT&CK connector
makes for the same name, so the link joins the existing actor. ATT&CK
techniques appear only in the threat intelligence Note.

### Notes

A Note's ID depends on the seed and the abstract, not on the text. A
re-enrichment whose numbers moved updates the Note in place instead of adding a
second one. Each Note body starts with the seed's value. An empty Note is not
created.

Threat levels in the catalog assessment follow the
[Whisper integration contract](https://www.whisper.security/docs/integrations/contract).
`UNKNOWN` from `whisper.assess` or `whisper.explain` gives one fixed line: "Not
assessed (UNKNOWN): Whisper holds no data on this. That is not a clean result."
Every other level, `NONE` and `INFO` included, is written as received. The
posture line and the `whisper.explain` line also state the coverage and what
it means: only `known-clean` means clean, `unassessed` does not. A level the graph did not return gives no
line, and is never printed as `UNKNOWN`.

| Abstract | Seeds | Content |
| --- | --- | --- |
| `Whisper threat intelligence` | IP, domain | The verdict level and score with what its coverage means, first and last listing, threat categories, then four feed blocks: threat feeds naming the seed, feeds naming a host that resolves to it, threat feeds the graph did not classify ("Whisper did not say which"), and other lists that are not about threats. Then threat actors, ATT&CK techniques, parts of the threat context the server could not read, and a caveat that the verdict is supporting evidence. |
| `Whisper domain profile` | domain | Company, registration and expiry dates, status, SPF, DMARC, DKIM and MTA-STS state, popularity rank. |
| `Whisper past DNS records` | IP, domain | DNS records that no longer hold, newest first. |
| `Whisper network profile` | AS | Operator, registry, network type and scope, AS rank, routed prefixes, listed addresses, highest threat level of its prefixes. |
| `Whisper network context` | IP | Announcing networks, announced and registered prefixes, routing flags, RPKI status, prefix threat level. |
| `Whisper SPF policy` | domain | SPF mechanisms grouped by kind. |
| `Whisper WHOIS phone contacts` | domain | Phone numbers from WHOIS (needs contact data in the plan). |
| `Whisper domain variants` | domain | Registered lookalike domains from `whisper.variants`, most similar first. Registration alone is not a sign of abuse. |
| `Whisper graph catalog assessment` | all | Operator identity, posture and score from the catalog procedures. |
| `Whisper results not shown` | all | One Note naming every category that hit its cap: pivots and web links with the real total where the graph gave one, address and AS lookups that came back with 50 ("Whisper found at least 50 hostnames that resolve to it; showing 50."), a domain's own A and AAAA records at 50, and DNS history that filled its 200 records. |
| `Whisper dropped non-RFC-1035 DNS records` | all | Names such as `_spf.example.com` that OpenCTI rejects as `domain-name` observables, with their edge type. |

### Graph enrichment via the whisper.security catalog

The connector runs the **canonical
[whisper.security catalog](https://github.com/whisper-sec/whisper-catalog)
procedures** on every enriched observable, so its enrichment tracks the catalog
rather than a bespoke query set:

| Procedure | What it adds | Docs |
| --- | --- | --- |
| `whisper.identify` | Operator identity: canonical name, category, roles, confidence | [identify](https://www.whisper.security/docs/whisper-graph/procedures/identify) |
| `whisper.assess` | Threat posture: label, band, coverage, evidence | [procedures](https://www.whisper.security/docs/whisper-graph/procedures) |
| `whisper.explain` | Threat score: level, score, explanation | [explain](https://www.whisper.security/docs/whisper-graph/procedures/explain) |

These are the procedures the catalog's
[indicator-enrichment](https://www.whisper.security/docs/recipes/dns-email) and
[infrastructure-mapping](https://www.whisper.security/docs/recipes/third-party-posture)
recipes are built on. Their signals fold into one
`Whisper graph catalog assessment` Note. `identify` runs for IPv4 and domain
seeds only; it returns nothing for IPv6 or an AS. `assess` and `explain` run for
every supported type. A procedure that fails does not stop the others.

The procedure definitions live in
[`src/connector/catalog.py`](./src/connector/catalog.py); update them there when
the catalog changes.

## Brand Protection Feed Import

If you track brands in Whisper Brand Protection, the image from this repository
can also import the lookalike domains Whisper finds for them. This is a connector of
its own: it registers in OpenCTI as an external import, next to the enrichment
connector, and runs on a schedule.

Start a second container from the image with another entry point and its own
`CONNECTOR_ID`:

```yaml
  connector-whisper-brand-protection:
    image: ghcr.io/whisper-sec/whisper-opencti:v1.2.2
    entrypoint: ["python", "-m", "src.feed_main"]
    restart: unless-stopped
    environment:
      - OPENCTI_URL=${OPENCTI_URL}
      - OPENCTI_TOKEN=${OPENCTI_TOKEN}
      - CONNECTOR_ID=${WHISPER_BRAND_CONNECTOR_ID} # not the enrichment connector's ID
      - WHISPER_API_KEY=${WHISPER_API_KEY}
      #- WHISPER_BRANDS=example.com,example.org
      #- WHISPER_BRAND_MIN_SEVERITY=medium
      #- CONNECTOR_DURATION_PERIOD=PT6H
```

The feed import is in the image built from this repository, from version 1.2.0.
That image is private: ask Whisper for access. The public image
`opencti/connector-whisper` holds only the enrichment connector.

| Env var | Required | Default | Description |
| --- | --- | --- | --- |
| `OPENCTI_URL`, `OPENCTI_TOKEN` | yes | - | As for the enrichment connector. |
| `CONNECTOR_ID` | yes | - | A UUIDv4 of its own. |
| `WHISPER_API_KEY` | yes | - | A Whisper API key of the account that tracks the brands. Never logged. |
| `WHISPER_BRANDS` | no | every brand the key can read | Brand domains to import, separated by commas. |
| `WHISPER_BRAND_MIN_SEVERITY` | no | `medium` | Lowest severity to import: `medium` or `high`. The feed has no Indicators below medium. |
| `CONNECTOR_DURATION_PERIOD` | no | `PT6H` | Time between two imports, as an ISO 8601 duration. |
| `CONNECTOR_NAME` | no | `Whisper Brand Protection` | Display name in the OpenCTI UI. |
| `WHISPER_BRAND_API_URL` | no | `https://console.whisper.security/api/watchdog/v1` | Base URL of the Brand Protection API. |

Do not set `CONNECTOR_TYPE`. Each entry point sets its own.

### What Gets Imported

Each lookalike at or above the minimum severity becomes an Indicator with a
pattern, linked to its domain with `based-on`. The addresses and name servers
the feed lists for the domain come along. Lookalikes below the minimum are left
out.

| Feed property | In OpenCTI |
| --- | --- |
| Severity | Score 50 for `medium`, 75 for `high`, 90 for `critical`, and the label `whisper-severity:<severity>` |
| Brand | Label `whisper-brand:<domain>` |
| Type, for example `typosquat` | Label `whisper-type:<type>` |
| Status, for example `needs-review` | Label `whisper-status:<status>` |
| Time of the last scan | `valid_from`, from which OpenCTI counts the expiry |

Later imports update the same objects. When a lookalike changes severity or
status, the next import removes its old label. When the feed no longer reports one, because
someone dismissed it or its severity dropped, its Indicator is revoked and gets
the label `whisper-status:closed`. If the feed reports it again, the Indicator
is reactivated. An Indicator you revoke yourself stays revoked, unless its
severity changes later: OpenCTI then starts it afresh. One that the enrichment
connector flagged as well is left alone. Raising `WHISPER_BRAND_MIN_SEVERITY`
also revokes what falls below it.

### When an Import Fails

A brand that cannot be read appears as a failed work item with the reason, and
the other brands are still imported. A rejected API key or a rate limit ends the
run, because the next brand would fail the same way. A failed run is not stored
as the last successful one. The connector tries again at the next interval.

## Debugging

### The connector doesn't appear in OpenCTI

- `make dev-logs | grep connector-whisper` (or `docker logs <container>`). If
  the connector container is in a crash-loop, the message-frame is usually a
  bad config error - most often missing `OPENCTI_URL`/`OPENCTI_TOKEN` or an
  invalid `CONNECTOR_ID`. The error names the missing or invalid field and
  does not print the values you gave, so keys and tokens stay out of the log.
- If the container is up but OpenCTI doesn't list it: the connector can't
  reach RabbitMQ. Check the platform-side `RABBITMQ__` env vars match and
  that the connector is on the same Docker network.
- Confirm with the OpenCTI GraphQL endpoint:
  ```bash
  curl -fsS -X POST http://localhost:8080/graphql \
    -H "Authorization: Bearer $OPENCTI_TOKEN" \
    -H "Content-Type: application/json" \
    -d '{"query":"{ connectors { name active connector_scope } }"}'
  ```

### Enrichment runs but no relationships appear

- Check the work item in OpenCTI: **Data → Connectors → Whisper → click a
  recent work item**. The status string from the connector is shown there -
  common ones:
  - `No Whisper data for <value>`: every lookup answered and none had data for
    that observable. Verify with `query` against the live API (e.g. via the
    Whisper MCP). If lookups failed or were skipped, the line says so after the
    value.
  - `entity type 'Url' not supported by Whisper enrichment`: the observable
    is out of scope for the MVP.
  - `...; skipped to stay within quota: ...`: the key's quota was low, so the
    least important lookups were not run. They are also in the connector log.
  - `...; not in the key's plan: ...`: the plan lacks that data (for example
    WHOIS contacts). The rest of the enrichment shipped.
  - `...; stopped early: <reason>; not run: a, b; failed: c`: the run
    stopped (a spent quota, a rejected key, or two outages in a row). The
    lookups after the stop are named under `not run`, those that tried and
    failed under `failed`. Check the connector log for the error. A lookup the
    server could not answer (an empty answer with an `-unavailable`,
    `-not-ready`, `-not-hosted` or `-unattached` advisory) is also named under
    `failed`, not read as "no data".
  - `the daily request quota of the Whisper API key is spent; it resets at
    ...` (or `hourly`): the work item fails. Wait for the reset time or use a
    key with more quota.
  - `the API key holds characters that a request header cannot carry`: the key
    is malformed. The message does not quote it. Re-copy the key.
  - `WhisperAuthError`: `WHISPER_API_KEY` is wrong or empty. Re-set it and
    restart the connector container. The work item fails.

### Whisper rate-limiting or timeouts

The connector retries 429, 5xx, and connection errors three times with
exponential backoff (configured in
[whisper_client.py](./src/connector/whisper_client.py)) and honours
`Retry-After` up to 60 seconds. A longer wait is not served, on any status: a
429 counts as a spent quota and a 5xx as an outage. After two outages in a row the remaining
lookups are not tried. If you see persistent `WhisperTransportError`s in the
logs, check Whisper's status and your account quota.

### "Connector started but enrichments don't trigger"

Confirm the observable's entity type is in `CONNECTOR_SCOPE`. The OpenCTI UI
will only offer the connector under **Enrichment** for entities matching the
scope.

### Following the full QA test matrix

The full test matrix lives in **[docs/qa-handoff.md](./docs/qa-handoff.md)**.
That doc contains:

- TC-01 through TC-30 covering green-path, edge-case, quota and failure scenarios
- The **list of known MVP non-goals** - please don't file bugs against these
- The **bug severity guide** (S1 critical → S4 cosmetic) and what to include
  in a bug report

Walk through each TC, then file any bugs in this repo's
[Issues](https://github.com/whisper-sec/whisper-opencti/issues) tab with the
appropriate severity.

## Additional Information

### Development

#### Local Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r src/requirements.txt -r requirements-dev.txt

make lint           # isort + black + flake8 + pylint (STIX-ID)
make test           # pytest
make dev-up         # start full OpenCTI + connector stack
```

The suite covers the HTTP client, queries, result parser, lookups, notes, STIX
mapper, and the connector callback. CI runs lint + tests + a Docker image build
on every PR to `main` and `develop` - see
[.github/workflows/ci.yml](./.github/workflows/ci.yml). A weekly smoke test
runs every production query once against the live graph; see
[docs/TESTING.md](./docs/TESTING.md).

#### Contribution Workflow

All changes follow a pre-PR validation workflow:

- Create a feature branch (never commit directly to `develop` or `main`).
- Run the local CI checks: `make lint && make test`.
- Push the feature branch and open a PR for human review (no direct pushes to protected branches).

**Use a feature branch + full validation for:**
- Bug fixes (especially those touching core logic)
- Security issues
- Constraint violations (RFC 1035, STIX ID generation, version mismatches)
- Changes affecting multiple modules

**Skip to direct implementation for:**
- Documentation-only changes
- Test additions that don't change connector behavior
- Simple configuration tweaks

### Repository Layout

```
.
├── .github/workflows/      # CI (lint, tests, docker build), weekly live smoke test
├── __metadata__/           # OpenCTI catalog manifest + logo
├── docs/
│   ├── architecture.md     # System design + module map
│   ├── SPECIFICATIONS.md   # Behaviour spec
│   ├── scenarios/          # Worked enrichment walk-throughs
│   └── qa-handoff.md       # QA test matrix + known limitations
├── src/
│   ├── main.py             # Entry point of the enrichment connector
│   ├── feed_main.py        # Entry point of the Brand Protection feed import
│   ├── requirements.txt    # Runtime deps (pycti, stix2, …) - in src/ per template
│   └── connector/
│       ├── connector.py        # OpenCTI callback, TLP and scope guards, bundle send
│       ├── enrichment.py       # Collects what the graph knows, per entity type
│       ├── lookups.py          # LookupRun: lookups inside the key's quota
│       ├── queries.py          # Cypher queries returning named columns
│       ├── result_parser.py    # One row → one node, keyed by type and value
│       ├── notes.py            # Note text
│       ├── catalog.py          # Canonical whisper.security catalog procedures
│       ├── converter_to_stix.py # Nodes, edges → STIX 2.1 bundle; Indicators, Intrusion Sets
│       ├── whisper_client.py   # HTTP client: retries, quota read, error mapping
│       ├── brand_feed.py       # Brand Protection feed import
│       ├── startup.py          # Waits for an OpenCTI that is still booting
│       ├── settings.py         # Typed configuration
│       └── exceptions.py
├── tests/                  # pytest suite
│   └── integration/        # Live smoke test (not collected by pytest)
├── Dockerfile
├── docker-compose.yml      # Connector-only snippet for existing OpenCTI deployments
├── docker-compose.base.yml # Shared OpenCTI stack (used by dev + qa flavours)
├── docker-compose.dev.yml  # Dev flavour - connector built from source
├── docker-compose.qa.yml   # QA flavour - connector pulled from GHCR
├── Makefile                # dev-up / qa-up / test / lint
├── config.yml.sample
├── .env.example            # Single source of truth; cp to .env (gitignored)
└── pyproject.toml
```

### Further Reading

- [docs/architecture.md](./docs/architecture.md) - system design and
  module map for engineers onboarding to the codebase.
- [docs/scenarios/](./docs/scenarios/) - three worked enrichment scenarios:
  the lookups, what comes back, and the resulting STIX shapes.
- [docs/qa-handoff.md](./docs/qa-handoff.md) - QA test matrix, known
  limitations, severity guide.

### Limitations

See [§4 Known limitations / non-goals for the MVP in qa-handoff.md](./docs/qa-handoff.md#4-known-limitations--non-goals-for-the-mvp)
for the authoritative list. The headline items today:

- Techniques appear only in the `Whisper threat intelligence` Note, not as
  STIX objects.
- Each seed is enriched with a fixed set of lookups, at most two hops from the
  seed. Open-ended multi-hop traversal is out of scope.
- Results are capped per edge type (50 facts, 25 per pivot category, 25 web
  links per direction). The `Whisper results not shown` Note says what was cut.
- `PREFIX`, `RIR`, `TLD`, `PHONE`, `CATEGORY` labels have no STIX object.
  Phone contacts and prefixes appear in Notes.
- `Url`, `StixFile`, `Email-Addr` are out of scope.
- IP addresses that Whisper labels `HOSTNAME` are reclassified at parse time,
  but the underlying Whisper data quirk persists.
- The connector knows its own key's quota only. It does not coordinate with
  other enrichments that share the key.
- An Indicator is not revoked when a later enrichment finds a lower verdict.
  It expires through OpenCTI's own decay rules.
- Custom STIX relationship types are not emitted (OpenCTI rejects them); the
  edge kind is preserved in the relationship `description`.
- The unit tests mock the API. A weekly smoke test runs every production query
  against the live graph and checks that the response keys still exist. It
  needs the repository secret `WHISPER_INTEGRATION_TEST_KEY` and does not
  compare data.

## License

Licensed under the [MIT License](./LICENSE).
