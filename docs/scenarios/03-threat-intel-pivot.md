# Scenario 3 - Threat-listed domain

**Seed**: a `Domain-Name` observable whose Whisper verdict is above `NONE`.
Use any domain that is on threat feeds when you run it.

**Goal**: read Whisper's verdict and the evidence behind it, and see which
objects it creates: a Note, an Indicator, and Intrusion Sets for named actors.

## What happens in OpenCTI

1. Create the `Domain-Name` observable.
2. **Enrichment → Whisper**.
3. The connector runs the lookups from [scenario 1](./01-domain-dns-pivot.md).
   The threat context lookup carries the verdict, the feeds and the actors.

## What the connector does

### The threat context lookup

```cypher
CALL whisper.context("<domain>") YIELD feeds, actors, techniques, truncated
OPTIONAL MATCH (n:HOSTNAME {name: "<domain>"})
RETURN feeds, actors, techniques, truncated, n.name AS name,
       n.verdictLevel AS verdictLevel, n.verdictScore AS verdictScore,
       n.verdictCoverage AS verdictCoverage, n.threatFirstSeen AS threatFirstSeen,
       ... threat flags and domain profile columns
```

It is one request. The same lookup serves IPs.

### The `Whisper threat intelligence` Note

The Note shows, in this order, only the parts the graph returned:

1. The verdict: level and score, what its coverage means (`known-clean`,
   `unassessed`, `malicious-evidenced`, `ambiguous` or `listing-stopped`), and
   when it applies a remark that the verdict is strong enough to block on, or
   that the listings concern single URLs rather than the host. A level of
   `UNKNOWN` prints no verdict line.
2. First and last listing time.
3. Threat categories (malware, phishing, and so on).
4. `Threat feeds naming it`: direct evidence.
5. `Threat feeds naming a host that resolves to it`: DNS-derived listings,
   which are weaker evidence.
6. `Threat feeds that name it or a host that resolves to it (Whisper did not
   say which)`: threat feeds the graph did not classify.
7. `Other lists, not about threats`.
8. Threat actors, and up to 10 ATT&CK techniques tagged on the seed or its
   actors.
9. A line naming categories Whisper holds more of than it returned, and a line
   naming parts of the threat context the server could not read (feeds,
   actors, techniques), so an empty block is not read as "none".
10. A caveat: the verdict is supporting evidence, not proof.

Feeds are listed 25 at most per block. Every value from the graph is folded
onto one line and capped.

### The Indicator

When the verdict has the coverage `malicious-evidenced` and its level is at
least `WHISPER_INDICATOR_MIN_LEVEL` (default `MEDIUM`), the bundle also holds:

```json
{
  "type": "indicator",
  "name": "<domain>",
  "pattern": "[domain-name:value = '<domain>']",
  "pattern_type": "stix",
  "labels": ["whisper:<level>"],
  "valid_from": "<last listing time>",
  "description": "Whisper verdict <level>. ... First listed on <date>.",
  "x_opencti_score": 50
}
```

Scores are 30, 50, 75 and 90 for `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`. OpenCTI
sets the confidence. `valid_from` is the last listing time, or now. OpenCTI
expires an Indicator a fixed time after `valid_from`, so counting from the
first listing would let a long-listed value arrive expired. The first listing
date is in the description.

A `based-on` relationship links the Indicator to the domain. Its ID comes from
the pattern, so a re-enrichment updates it, and an outdated `whisper:<level>`
label is removed. A later, lower verdict does not revoke the Indicator. It
expires through OpenCTI's own decay rules. Verdicts with the coverage `known-clean` or `ambiguous` never
create one, whatever the level. The same rule applies to every IP or domain
neighbour that carries a verdict. Set `WHISPER_INDICATOR_MIN_LEVEL=OFF` to
create none.

### Intrusion Sets

Each actor name in `actors` becomes an `Intrusion Set` with a `related-to`
relationship from the seed (description `threat-actor-attribution`). The ID
matches the one the MITRE ATT&CK connector makes for the same name, so the link
joins the existing actor. Techniques stay in the Note.

### Web links

If the seed has web links, two lookups run (outbound and inbound, 25 each). The
neighbours come back as `domain-name` SCOs with `related-to` descriptions
`links-to-outbound` (seed to neighbour) and `links-to-inbound` (neighbour to
seed). If the graph holds more, the `Whisper results not shown` Note states
the real total.

## What you should see in OpenCTI

- **Observations → Indicators**: the Indicator, if the verdict qualified.
- **Analyses → Notes**: `Whisper threat intelligence`, and the other domain
  Notes.
- **Threats → Intrusion sets**: the actors named, linked to the observable.

## What is not in the bundle

- ATT&CK techniques as objects. They are in the Note only.
- An Indicator for a node whose verdict is known-clean, ambiguous, or below
  the configured level.
