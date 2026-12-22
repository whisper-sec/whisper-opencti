"""Smoke test of the connector's queries against the live Whisper graph.

Runs each production query once and checks that the answer still has the
columns and values the connector reads. It is a tripwire for API changes, not
a regression suite, and ``pytest`` does not collect it.

Usage: ``WHISPER_API_KEY=... python -m tests.integration.smoke``
"""

import os
import sys
from dataclasses import dataclass

from src.connector import queries
from src.connector.catalog import procedures_for
from src.connector.exceptions import WhisperClientError, WhisperEntitlementError
from src.connector.whisper_client import CypherResult, WhisperClient

API_URL = "https://graph.whisper.security"
DOMAIN, IPV4, IPV6, ASN = "dns.google", "8.8.8.8", "2001:4860:4860::8888", "AS15169"


@dataclass(frozen=True)
class Check:
    """One query, the columns it must return, and those that must hold a value."""

    name: str
    query: str
    columns: tuple[str, ...]
    filled: tuple[str, ...] = ()


def checks() -> list[Check]:
    neighbour = queries.NEIGHBOUR_COLUMNS
    filled = ("rel", "label", "name")
    history = ("rrtype", "value", "current")
    found = [
        Check(
            f"{kind} threat context",
            queries.seed_query(kind, value),
            (*queries.SEED_COLUMNS, "verdictLevel"),
            ("name",),
        )
        for kind, value in (
            ("Domain-Name", DOMAIN),
            ("IPv4-Addr", IPV4),
            ("IPv6-Addr", IPV6),
        )
    ]
    found += [
        Check(
            "AS profile",
            queries.seed_query("Autonomous-System", ASN),
            ("name", "orgName", "asRank"),
            ("name", "orgName"),
        ),
        Check(
            "domain records", queries.domain_outbound_query(DOMAIN), neighbour, filled
        ),
        Check(
            "domain name servers",
            queries.domain_inbound_query(DOMAIN),
            neighbour,
            filled,
        ),
        Check("WHOIS contacts", queries.domain_contacts_query(DOMAIN), neighbour),
        Check(
            "outbound links",
            queries.domain_links_query(DOMAIN, inbound=False),
            neighbour,
        ),
        Check(
            "inbound links", queries.domain_links_query(DOMAIN, inbound=True), neighbour
        ),
        Check(
            "subdomain count",
            queries.pivot_count_query(DOMAIN, "CHILD_OF", inbound=True),
            ("total",),
            ("total",),
        ),
        Check("lookalikes", queries.variants_query(DOMAIN), ("variant", "method")),
        Check("DNS history", queries.dns_history_query("Domain-Name", DOMAIN), history),
        Check(
            "reverse DNS history", queries.dns_history_query("IPv4-Addr", IPV4), history
        ),
        Check(
            "IP neighbours",
            queries.ip_neighbours_query("IPv4-Addr", IPV4),
            neighbour,
            filled,
        ),
        Check(
            "reverse DNS",
            queries.ip_reverse_dns_query("IPv4-Addr", IPV4),
            neighbour,
            filled,
        ),
        Check(
            "announcing network",
            queries.ip_network_query("IPv4-Addr", IPV4),
            ("prefix", "asn", "orgName", "threatLevel", "isAnycast"),
            ("prefix", "asn"),
        ),
        Check(
            "registered prefix",
            queries.ip_static_prefix_query("IPv4-Addr", IPV4),
            ("prefix",),
            ("prefix",),
        ),
        Check("AS neighbours", queries.asn_neighbours_query(ASN), neighbour, filled),
    ]
    found += [
        Check(p.name, p.cypher.replace("$v", f'"{IPV4}"'), p.columns)
        for p in procedures_for("IPv4-Addr")
    ]
    return found


def problems(check: Check, result: CypherResult) -> list[str]:
    """What changed in the answer, naming the query and the response key."""
    missing = [c for c in check.columns if c not in result.columns]
    if missing:
        return [f"{check.name}: response key {key!r} is missing" for key in missing]
    if check.filled and not result.rows:
        return [f"{check.name}: no rows"]
    return [
        f"{check.name}: response key {key!r} is empty in every row"
        for key in check.filled
        if all(row.get(key) is None for row in result.rows)
    ]


def main() -> int:
    client = WhisperClient(API_URL, os.environ["WHISPER_API_KEY"])
    failures: list[str] = []
    for check in checks():
        try:
            found = problems(check, client.execute_cypher(check.query))
        except WhisperEntitlementError as exc:
            # A plan without this data still answers correctly.
            print(f"not in plan  {check.name}: {exc}")
            continue
        except WhisperClientError as exc:
            found = [f"{check.name}: {exc}"]
        print(f"{'FAILED' if found else 'ok':<11}  {check.name}")
        failures += found
    for failure in failures:
        print(f"::error title=Whisper graph smoke test::{failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
