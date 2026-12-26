"""An inner template with no value for its output column matches nothing."""

from __future__ import annotations

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import XSD

from ontology_query_templates import (
    Parameter,
    Plan,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
    check_template,
    compile_plan,
    default_templates,
)
from ontology_query_templates.plan import _always_bound

TQ_NS = "https://arango.ai/ns/ontology-query-templates#"
E = "https://example.org/e#"
DATA = f"""
@prefix c: <{E}> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
c:Account a owl:Class . c:Contact a owl:Class .
c:accountName a owl:DatatypeProperty ; rdfs:domain c:Account ; rdfs:range xsd:string .
c:employerName a owl:DatatypeProperty ; rdfs:domain c:Contact ; rdfs:range xsd:string .
c:a1 a c:Account ; c:accountName "One" .
c:a2 a c:Account ; c:accountName "Two" .
c:p1 a c:Contact ; c:employerName "One" .
c:p2 a c:Contact .
"""


def _graph() -> Graph:
    return Graph().parse(data=DATA, format="turtle")


@pytest.mark.parametrize("inline_flat", [False, True])
@pytest.mark.parametrize(("contact", "accounts"), [("p1", [E + "a1"]), ("p2", [])])
def test_automatic_details_with_a_missing_value_fill_nothing(
    contact: str, accounts: list[str], inline_flat: bool
) -> None:
    g = _graph()
    plan = Plan.from_dict(
        {
            "use": "accountByName",
            "inputs": {
                "name": {
                    "use": "contactDetails",
                    "inputs": {"item": E + contact},
                    "output": "employerName",
                }
            },
        }
    )
    compiled = compile_plan(plan, default_templates(g), inline_flat=inline_flat)
    assert [str(row[0]) for row in g.query(compiled.sparql)] == accounts


@pytest.mark.parametrize("inline_flat", [False, True])
@pytest.mark.parametrize(
    "select",
    [
        f"SELECT ?n WHERE {{ ?c a <{E}Contact> OPTIONAL {{ ?c <{E}none> ?n }} }}",
        f"SELECT ?n WHERE {{ ?c a <{E}Contact> }}",
        f"SELECT ?n WHERE {{ ?c a <{E}Contact> FILTER(!BOUND(?n)) }}",
        f"SELECT (1 / 0 AS ?n) WHERE {{ ?c a <{E}Contact> }}",
        f"SELECT ?n WHERE {{ SELECT ?c ?n WHERE {{ ?c a <{E}Contact> }} }}",
        f"SELECT ?n (COUNT(?c) AS ?k) WHERE {{ ?c <{E}none> ?n }}",
        f"SELECT ?n WHERE {{ ?c <{E}none> ?n }} HAVING(COUNT(?c) = 0)",
    ],
    ids=[
        "optional",
        "never-bound",
        "only-in-a-filter",
        "failed-expression",
        "sub-query",
        "aggregate-without-group-by",
        "having-without-group-by",
    ],
)
def test_an_output_column_without_a_value_matches_nothing(select: str, inline_flat: bool) -> None:
    inner = QueryTemplate(
        iri=URIRef(TQ_NS + "inner"),
        local_name="inner",
        select=select,
        returns=(ReturnColumn(var="n", datatype=XSD.string),),
    )
    outer = QueryTemplate(
        iri=URIRef(TQ_NS + "outer"),
        local_name="outer",
        select=f"SELECT ?a WHERE {{ ?a <{E}accountName> $name }}",
        parameters=(Parameter(path=URIRef(TQ_NS + "name"), name="name", datatype=XSD.string),),
    )
    plan = Plan.from_dict({"use": "outer", "inputs": {"name": {"use": "inner", "output": "n"}}})
    compiled = compile_plan(plan, TemplateCatalog((inner, outer)), inline_flat=inline_flat)
    assert list(_graph().query(compiled.sparql)) == []


@pytest.mark.parametrize(
    ("select", "bound"),
    [
        ("SELECT ?n WHERE { ?c ?p ?n }", True),
        ("SELECT ?n WHERE { ?c ?p ?n OPTIONAL { ?c ?q ?z } } ORDER BY ?n LIMIT 1", True),
        ("SELECT ?n WHERE { ?c ?p ?o OPTIONAL { ?c ?q ?n } }", False),
        ("SELECT ?n WHERE { { ?c ?p ?n } UNION { ?c ?p ?o } }", False),
        ("SELECT ?n WHERE { ?c ?p ?o BIND(?o AS ?n) }", False),
        ("SELECT (SAMPLE(?o) AS ?n) WHERE { ?c ?p ?o }", False),
        ("SELECT ?n WHERE { SELECT ?n WHERE { ?c ?p ?o } }", False),
    ],
)
def test_which_outputs_are_sure_to_have_a_value(select: str, bound: bool) -> None:
    assert _always_bound(select, "n") is bound


# --- escapes in prefixed names -------------------------------------------------


@pytest.mark.parametrize("value", ["me", " ?p } #", ' "quoted" } UNION { ?x ?y ?z } #'])
def test_an_escaped_dollar_in_a_name_is_not_a_blank(value: str) -> None:
    tmpl = QueryTemplate(
        iri=URIRef(TQ_NS + "t"),
        local_name="t",
        select="SELECT ?x WHERE { ?x c:price\\$v ?p . ?x c:owner $v }",
        parameters=(Parameter(path=URIRef(TQ_NS + "v"), name="v", datatype=XSD.string),),
        prefixes=(("c", E),),
    )
    check_template(tmpl)
    plan = Plan.from_dict({"use": "t", "inputs": {"v": value}})
    sparql = compile_plan(plan, TemplateCatalog((tmpl,))).sparql
    assert "c:price\\$v ?p . ?x c:owner " in sparql
    g = Graph()
    for i in range(3):
        for local in ("price$v", "price\\$v", 'price"', 'price\\"'):
            g.add((URIRef(f"{E}o{i}"), URIRef(E + local), Literal(i)))
    g.add((URIRef(E + "o0"), URIRef(E + "owner"), Literal(value)))
    assert [str(row[0]) for row in g.query(sparql)] == [E + "o0"]
