"""Automatic templates a federation can plan: search by a named property, links
both ways, and links declared as a shared key (contextual-data-fabric#558)."""

from __future__ import annotations

import pytest
from rdflib import Graph, URIRef
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates import (
    KeyLink,
    Plan,
    TemplateCatalog,
    TemplateError,
    check_template,
    compile_plan,
    default_templates,
)

_ONTO = """
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix c: <urn:c#> .

c:Account a owl:Class .
c:Contact a owl:Class .
c:Contract a owl:Class .
c:Usage a owl:Class .

c:accountName a owl:DatatypeProperty ; rdfs:domain c:Account ; rdfs:range xsd:string .
c:accountId a owl:DatatypeProperty ; rdfs:domain c:Account ; rdfs:range xsd:string .
c:fullName a owl:DatatypeProperty ; rdfs:domain c:Contact ; rdfs:range xsd:string .
c:nickname a owl:DatatypeProperty ; rdfs:domain c:Contact ; rdfs:range xsd:string .
c:value a owl:DatatypeProperty ; rdfs:domain c:Contract ; rdfs:range xsd:decimal .
c:contractsToAccounts a owl:ObjectProperty ; rdfs:domain c:Contract ; rdfs:range c:Account .
c:usageAccountId a owl:DatatypeProperty ; rdfs:domain c:Usage ; rdfs:range xsd:string .
c:period a owl:DatatypeProperty ; rdfs:domain c:Usage ; rdfs:range xsd:string .
c:parentAccountId a owl:DatatypeProperty ; rdfs:domain c:Account ; rdfs:range xsd:string .
"""

C = "urn:c#"
ACCOUNT, USAGE = URIRef(C + "Account"), URIRef(C + "Usage")
USAGE_LINK = KeyLink(USAGE, URIRef(C + "usageAccountId"), ACCOUNT, URIRef(C + "accountId"))
PARENT_LINK = KeyLink(ACCOUNT, URIRef(C + "parentAccountId"), ACCOUNT, URIRef(C + "accountId"))


def _catalog(*links: KeyLink) -> TemplateCatalog:
    catalog = default_templates(Graph().parse(data=_ONTO, format="turtle"), key_links=links)
    for tmpl in catalog.templates:
        check_template(tmpl)
        prepareQuery(tmpl.sparql)
    return catalog


def _triples(sparql: str) -> list[tuple[object, object, object]]:
    found: list[tuple[object, object, object]] = []

    def visit(node: object) -> None:
        if hasattr(node, "name") and getattr(node, "name", None) == "BGP":
            found.extend(node["triples"])  # type: ignore[index]
        if isinstance(node, dict):
            for value in node.values():
                visit(value)
        elif isinstance(node, list | tuple):
            for value in node:
                visit(value)

    visit(prepareQuery(sparql).algebra)
    return found


# --- search by name ----------------------------------------------------------


def test_the_search_by_name_names_the_class_s_own_name_property() -> None:
    tmpl = _catalog().get("accountByName")
    assert URIRef(C + "accountName") in {p for _, p, _ in _triples(tmpl.sparql)}
    assert "rdf-schema#label" not in tmpl.sparql and "?nameProp" not in tmpl.sparql
    assert [p.name for p in tmpl.parameters] == ["name"]
    assert [r.class_iri for r in tmpl.returns] == [ACCOUNT]


def test_no_predicate_in_a_search_by_name_is_a_variable() -> None:
    for tmpl in _catalog().templates:
        if "By" in tmpl.local_name:
            assert all(isinstance(p, URIRef) for _, p, _ in _triples(tmpl.sparql))


def test_a_class_with_two_name_properties_gets_a_search_on_each() -> None:
    names = {t.local_name for t in _catalog().templates if t.local_name.startswith("contactBy")}
    assert names == {"contactByFullName", "contactByNickname"}


def test_a_class_with_no_name_property_gets_no_search_by_name() -> None:
    names = {t.local_name for t in _catalog().templates}
    assert not any(n.startswith(("contractBy", "usageBy")) for n in names)


# --- object properties, both ways ----------------------------------------------


def test_an_object_property_gives_a_template_each_way() -> None:
    catalog = _catalog()
    forward = catalog.get("contractContractsToAccounts")
    inverse = catalog.get("accountFromContractViaContractsToAccounts")
    assert forward.parameters[0].class_iri == URIRef(C + "Contract")
    assert inverse.parameters[0].class_iri == ACCOUNT
    assert [r.class_iri for r in inverse.returns] == [URIRef(C + "Contract")]
    assert inverse.for_class == ACCOUNT


# --- links declared as a shared key ----------------------------------------------


def test_a_key_link_gives_a_template_each_way() -> None:
    catalog = _catalog(USAGE_LINK)
    forward = catalog.get("usageToAccountViaUsageAccountId")
    backward = catalog.get("accountFromUsageViaUsageAccountId")
    assert (forward.parameters[0].class_iri, forward.returns[0].class_iri) == (USAGE, ACCOUNT)
    assert (backward.parameters[0].class_iri, backward.returns[0].class_iri) == (ACCOUNT, USAGE)
    # The two key properties are joined on one variable, and the blank's class
    # is written into the query.
    by_property = {p: (s, o) for s, p, o in _triples(backward.sparql)}
    from_key = by_property[URIRef(C + "usageAccountId")]
    to_key = by_property[URIRef(C + "accountId")]
    assert from_key[1] == to_key[1]
    assert str(to_key[0]) == "item" and str(from_key[0]) == "related"
    assert "a <urn:c#Account>" in backward.sparql


def test_without_key_links_there_are_no_key_link_templates() -> None:
    names = [t.local_name for t in _catalog().templates]
    assert not any(n.endswith("ViaUsageAccountId") for n in names)


def test_a_link_of_a_class_to_itself_gives_two_distinct_templates() -> None:
    names = {t.local_name for t in _catalog(PARENT_LINK).templates}
    assert {"accountToAccountViaParentAccountId", "accountFromAccountViaParentAccountId"} <= names


def test_a_key_link_outside_the_classes_asked_for_is_left_out() -> None:
    ontology = Graph().parse(data=_ONTO, format="turtle")
    contract = URIRef(C + "Contract")
    catalog = default_templates(ontology, class_iris=(contract,), key_links=(USAGE_LINK,))
    assert not any("Usage" in t.local_name for t in catalog.templates)


def test_a_key_link_iri_that_is_not_writable_is_refused_not_pasted() -> None:
    bad = KeyLink(USAGE, URIRef(C + "x> ?a ?b ?c . <urn:y"), ACCOUNT, URIRef(C + "accountId"))
    with pytest.raises(TemplateError):
        _catalog(bad)


# --- they chain ---------------------------------------------------------------------


def test_name_search_then_key_link_then_details_compile_three_deep() -> None:
    catalog = _catalog(USAGE_LINK)
    plan = Plan.from_dict(
        {
            "use": "usageDetails",
            "inputs": {
                "item": {
                    "use": "accountFromUsageViaUsageAccountId",
                    "output": "related",
                    "inputs": {
                        "item": {
                            "use": "accountByName",
                            "output": "item",
                            "inputs": {"name": "Northwind Analytics, Inc."},
                        }
                    },
                }
            },
        }
    )
    compiled = compile_plan(plan, catalog)
    assert compiled.depth == 3
    assert '"Northwind Analytics, Inc."' in compiled.sparql
    prepareQuery(compiled.sparql)
