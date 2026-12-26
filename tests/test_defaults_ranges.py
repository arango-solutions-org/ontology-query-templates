"""Automatic templates for literal ranges outside XSD, and for repeated input."""

from __future__ import annotations

import pytest
from rdflib import Graph, URIRef

from ontology_query_templates import (
    KeyLink,
    Plan,
    TemplateCatalog,
    check_template,
    compile_plan,
    default_templates,
)

E = "https://example.org/e#"
PERSON, TEAM = URIRef(E + "Person"), URIRef(E + "Team")
PREFIXES = f"""
@prefix c: <{E}> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
c:Person a owl:Class . c:Team a owl:Class .
"""


def _catalog(ttl: str, **kw: object) -> TemplateCatalog:
    graph = Graph().parse(data=PREFIXES + ttl, format="turtle")
    catalog = default_templates(graph, **kw)  # type: ignore[arg-type]
    for tmpl in catalog.templates:
        check_template(tmpl)
    return catalog


@pytest.mark.parametrize(
    "rng", ["rdfs:Literal", "rdf:langString", "rdf:HTML", "rdf:XMLLiteral", "rdf:PlainLiteral"]
)
def test_a_literal_range_is_a_value_and_not_a_link(rng: str) -> None:
    catalog = _catalog(f"c:nickName a rdf:Property ; rdfs:domain c:Person ; rdfs:range {rng} .")
    names = {t.local_name for t in catalog.templates}
    assert names == {"personByName", "personDetails", "teamDetails"}
    assert [r.var for r in catalog.get("personDetails").returns] == ["nickName"]


def test_a_class_range_is_still_a_link_each_way() -> None:
    catalog = _catalog("c:team a rdf:Property ; rdfs:domain c:Person ; rdfs:range c:Team .")
    names = {t.local_name for t in catalog.templates}
    assert {"personTeam", "teamFromPersonViaTeam"} <= names


def test_a_search_on_a_language_tagged_name_finds_it_in_any_language() -> None:
    ttl = "c:fullName a owl:DatatypeProperty ; rdfs:domain c:Person ; rdfs:range rdf:langString ."
    data = Graph().parse(
        data=PREFIXES
        + 'c:p1 a c:Person ; c:fullName "Ann"@en . c:p2 a c:Person ; c:fullName "Ann"@de .'
        'c:p3 a c:Person ; c:fullName "Bob"@en . c:p4 a c:Person ; c:fullName "Ann" .',
        format="turtle",
    )
    plan = Plan.from_dict({"use": "personByName", "inputs": {"name": "Ann"}})
    rows = data.query(compile_plan(plan, _catalog(ttl)).sparql)
    assert {str(row[0]) for row in rows} == {E + "p1", E + "p2", E + "p4"}


def test_a_search_on_a_plain_name_keeps_its_one_pattern() -> None:
    ttl = "c:fullName a owl:DatatypeProperty ; rdfs:domain c:Person ."
    assert "FILTER" not in _catalog(ttl).get("personByName").select


def test_a_class_or_key_link_passed_twice_counts_once() -> None:
    link = KeyLink(PERSON, URIRef(E + "teamId"), TEAM, URIRef(E + "id"))
    once = _catalog("", class_iris=(PERSON,), key_links=(link,))
    twice = _catalog("", class_iris=(PERSON, PERSON), key_links=(link, link))
    assert twice.templates == once.templates
    assert len(once.templates) == 3
