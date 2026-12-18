from __future__ import annotations

from pathlib import Path

from rdflib import Graph, URIRef

from ontology_query_templates import (
    check_template,
    default_templates,
    describe_templates,
)

FIXTURE = Path(__file__).parent / "fixtures" / "account_contracts.ttl"
ACCOUNT = URIRef("https://example.org/onto#Account")
PARTY = URIRef("https://example.org/onto#Party")


def test_default_templates_for_account() -> None:
    ontology = Graph().parse(FIXTURE, format="turtle")
    catalog = default_templates(ontology, class_iris=(ACCOUNT,))
    names = {t.local_name for t in catalog.templates}
    assert any(n.endswith("ByName") for n in names)
    assert any(n.endswith("Details") for n in names)
    for tmpl in catalog.templates:
        check_template(tmpl)


def test_describe_templates_is_compact() -> None:
    ontology = Graph().parse(FIXTURE, format="turtle")
    catalog = default_templates(ontology, class_iris=(ACCOUNT,))
    text = describe_templates(catalog)
    assert "ByName" in text or "byName" in text.lower() or "Account" in text
    assert "Northwind" not in text  # no sample values


def test_details_for_a_class_without_properties_checks() -> None:
    ontology = Graph().parse(FIXTURE, format="turtle")
    details = default_templates(ontology, class_iris=(PARTY,)).get("partyDetails")
    check_template(details)
    assert [r.var for r in details.returns] == ["instance"]


def test_default_templates_are_approved_per_d6() -> None:
    ontology = Graph().parse(FIXTURE, format="turtle")
    assert all(t.approved for t in default_templates(ontology).templates)
