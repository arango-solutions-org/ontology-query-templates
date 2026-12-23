from __future__ import annotations

import re
from pathlib import Path

import pytest
from rdflib import Graph, URIRef
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates import (
    check_template,
    default_templates,
    describe_templates,
)
from ontology_query_templates.model import TemplateError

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


_TWO_NAMESPACES = """
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix a: <https://example.org/a#> .
@prefix b: <https://example.org/b#> .

a:Account a owl:Class .
b:Account a owl:Class .
a:Contract a owl:Class .
a:start-date a owl:DatatypeProperty ; rdfs:domain a:Contract ; rdfs:range xsd:date .
a:start_date a owl:DatatypeProperty ; rdfs:domain a:Contract ; rdfs:range xsd:date .
a:item a owl:DatatypeProperty ; rdfs:domain a:Contract ; rdfs:range xsd:string .
a:owner a owl:ObjectProperty ; rdfs:domain a:Contract ; rdfs:range a:Account .
b:owner a owl:ObjectProperty ; rdfs:domain a:Contract ; rdfs:range b:Account .
a:name a owl:DatatypeProperty ; rdfs:domain a:Account ; rdfs:range xsd:string .
b:name a owl:DatatypeProperty ; rdfs:domain b:Account ; rdfs:range xsd:string .
"""


def test_classes_with_the_same_local_name_get_distinct_templates() -> None:
    ontology = Graph().parse(data=_TWO_NAMESPACES, format="turtle")
    catalog = default_templates(ontology)
    by_name = [t for t in catalog.templates if t.local_name.startswith("accountByName")]
    assert len(by_name) == 2
    assert {t.for_class for t in by_name} == {
        URIRef("https://example.org/a#Account"),
        URIRef("https://example.org/b#Account"),
    }
    owner_links = [t for t in catalog.templates if t.local_name.startswith("contractOwner")]
    assert len(owner_links) == 2
    for tmpl in catalog.templates:
        check_template(tmpl)


def test_default_template_names_are_stable() -> None:
    ontology = Graph().parse(data=_TWO_NAMESPACES, format="turtle")
    first = [t.local_name for t in default_templates(ontology).templates]
    second = [t.local_name for t in default_templates(ontology).templates]
    assert first == second
    # A name that does not collide keeps its plain form.
    assert "contractDetails" in first


def test_property_names_become_valid_distinct_variables() -> None:
    ontology = Graph().parse(data=_TWO_NAMESPACES, format="turtle")
    catalog = default_templates(ontology)
    details = catalog.get("contractDetails")
    check_template(details)
    names = [r.var for r in details.returns]
    assert len(names) == len(set(names)) == 3
    assert "item" not in names  # the blank is $item
    assert all(re.fullmatch(r"[A-Za-z0-9_]+", n) for n in names)
    assert prepareQuery(details.sparql).algebra["PV"]


def test_details_for_a_class_without_properties_checks() -> None:
    ontology = Graph().parse(FIXTURE, format="turtle")
    details = default_templates(ontology, class_iris=(PARTY,)).get("partyDetails")
    check_template(details)
    assert [r.var for r in details.returns] == ["instance"]


def test_default_templates_are_approved_per_d6() -> None:
    ontology = Graph().parse(FIXTURE, format="turtle")
    assert all(t.approved for t in default_templates(ontology).templates)


@pytest.mark.parametrize(
    "triples",
    [
        # A property IRI that, written raw, adds "?related ?anyP ?anyO" and
        # comments out the rest: an approved template returning every subject.
        "<http://e/A> a owl:Class .\n"
        r"<http://e/p\u003E ?r0 . ?related ?anyP ?anyO \u0023> a owl:ObjectProperty ;"
        " rdfs:domain <http://e/A> ; rdfs:range <http://e/A> .",
        r"<http://e/A\u003E \u007D UNION \u007B ?item ?p ?o> a owl:Class .",
        "<http://e/A> a owl:Class .\n"
        r"<http://e/d\u003E ?x \u007D> a owl:DatatypeProperty ; rdfs:domain <http://e/A> .",
    ],
)
def test_an_ontology_iri_that_is_not_writable_is_refused_not_pasted(triples: str) -> None:
    ttl = (
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n" + triples
    )
    with pytest.raises(TemplateError, match="not an absolute IRI"):
        default_templates(Graph().parse(data=ttl, format="turtle"))
