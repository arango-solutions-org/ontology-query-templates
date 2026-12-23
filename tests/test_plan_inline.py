"""``compile_plan(..., inline_flat=True)``: a flat inner template joins the
outer group directly and gives the answers its sub-query would."""

from __future__ import annotations

from collections import Counter

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, XSD
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates import (
    Parameter,
    Plan,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
    compile_plan,
)
from ontology_query_templates._sparql_text import tokenize

ONTO = "https://example.org/onto#"
TQ_NS = "https://arango.ai/ns/ontology-query-templates#"
ACCOUNT = URIRef(ONTO + "Account")
CONTRACT = URIRef(ONTO + "Contract")


def _t(name: str, select: str, *params: Parameter, returns: tuple[ReturnColumn, ...] = ()):
    return QueryTemplate(
        iri=URIRef(TQ_NS + name), local_name=name, select=select, parameters=params, returns=returns
    )


def _p(name: str, **kw: object) -> Parameter:
    return Parameter(path=URIRef(TQ_NS + name), name=name, **kw)  # type: ignore[arg-type]


BY_NAME = _t(
    "byName",
    "SELECT ?account WHERE {\n  ?account a <https://example.org/onto#Account> ;\n"
    "    <https://example.org/onto#name> $name . # find by exact name\n}",
    _p("name", datatype=XSD.string),
    returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
)
CONTRACTS = _t(
    "contracts",
    "SELECT ?contract ?value WHERE { ?contract <https://example.org/onto#account> $acct ;"
    " <https://example.org/onto#value> ?value }",
    _p("acct", class_iri=ACCOUNT),
)
PLAN = {
    "use": "contracts",
    "inputs": {"acct": {"use": "byName", "inputs": {"name": "N"}, "output": "account"}},
}


def _data() -> Graph:
    g = Graph()
    o = ONTO
    for acct, name in (("a1", "N"), ("a2", "N"), ("a3", "M")):
        g.add((URIRef(o + acct), RDF.type, ACCOUNT))
        g.add((URIRef(o + acct), URIRef(o + "name"), Literal(name)))
        g.add((URIRef(o + acct), URIRef(o + "v"), Literal(1)))
        g.add((URIRef(o + acct), URIRef(o + "v"), Literal(2)))
    for contract, acct, value in (("k1", "a1", 10), ("k2", "a2", 20), ("k3", "a3", 30)):
        g.add((URIRef(o + contract), URIRef(o + "account"), URIRef(o + acct)))
        g.add((URIRef(o + contract), URIRef(o + "value"), Literal(value)))
        g.add((URIRef(o + contract), URIRef(o + "w"), Literal(value)))
    return g


def _answers(sparql: str) -> Counter[tuple[object, ...]]:
    """The query's rows on :func:`_data`, as a bag: inlining must keep each
    row's multiplicity, not only the set."""
    return Counter(tuple(row) for row in _data().query(sparql))


def _selects(sparql: str) -> int:
    """SELECT keywords in *sparql*, which must parse: 1 for a query with no
    sub-query, and 2 more for each inner template kept as a sub-query (the
    wrapper that renames its output, and its own SELECT)."""
    prepareQuery(sparql)
    return sum(1 for t in tokenize(sparql) if t.is_keyword("SELECT"))


def _both(plan: dict, catalog: TemplateCatalog) -> tuple[str, str]:
    p = Plan.from_dict(plan)
    return (
        compile_plan(p, catalog).sparql,
        compile_plan(p, catalog, inline_flat=True).sparql,
    )


def test_a_flat_inner_template_joins_without_a_sub_query_and_answers_the_same() -> None:
    sub, inline = _both(PLAN, TemplateCatalog(templates=(CONTRACTS, BY_NAME)))
    assert _selects(sub) == 3
    assert _selects(inline) == 1
    assert _answers(inline) == _answers(sub)
    assert len(_answers(inline)) == 2  # k1 and k2: the two accounts named N


def test_the_default_still_compiles_a_sub_query() -> None:
    compiled = compile_plan(Plan.from_dict(PLAN), TemplateCatalog(templates=(CONTRACTS, BY_NAME)))
    assert _selects(compiled.sparql) == 3
    assert "?oqt1_account" in compiled.sparql


def test_an_inner_variable_does_not_meet_an_outer_one_of_the_same_name() -> None:
    # The inner template also binds ?value (two per account); the outer
    # returns its own ?value. Joined on the name, the outer rows would vanish.
    inner = _t(
        "inner",
        "SELECT ?account ?value WHERE { ?account <https://example.org/onto#v> ?value ."
        ' ?account <https://example.org/onto#name> "N" }',
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT), ReturnColumn(var="value")),
    )
    outer = _t(
        "outer",
        "SELECT ?value WHERE { ?c <https://example.org/onto#account> $acct ;"
        " <https://example.org/onto#w> ?value }",
        _p("acct", class_iri=ACCOUNT),
    )
    plan = {"use": "outer", "inputs": {"acct": {"use": "inner", "output": "account"}}}
    sub, inline = _both(plan, TemplateCatalog(templates=(inner, outer)))
    assert _selects(inline) == 1
    # Each account has two ?v rows, so each contract appears twice: a bag.
    assert _answers(inline) == _answers(sub)
    assert sum(_answers(inline).values()) == 4


def test_a_filter_in_the_inner_template_is_kept() -> None:
    inner = _t(
        "named",
        "SELECT ?account WHERE { ?account <https://example.org/onto#name> ?n FILTER(?n = $name) }",
        _p("name", datatype=XSD.string),
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
    )
    plan = {
        "use": "contracts",
        "inputs": {"acct": {"use": "named", "inputs": {"name": "M"}, "output": "account"}},
    }
    sub, inline = _both(plan, TemplateCatalog(templates=(CONTRACTS, inner)))
    assert _selects(inline) == 1
    assert "FILTER" in inline
    assert _answers(inline) == _answers(sub)
    assert len(_answers(inline)) == 1


def test_three_flat_templates_inline_into_one_group() -> None:
    owner = _t(
        "owner",
        "SELECT ?account WHERE { $contract <https://example.org/onto#account> ?account }",
        _p("contract", class_iri=CONTRACT),
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
    )
    first = _t(
        "first",
        "SELECT ?contract WHERE { ?contract <https://example.org/onto#account> ?a ."
        " ?a <https://example.org/onto#name> $name }",
        _p("name", datatype=XSD.string),
        returns=(ReturnColumn(var="contract", class_iri=CONTRACT),),
    )
    plan = {
        "use": "contracts",
        "inputs": {
            "acct": {
                "use": "owner",
                "output": "account",
                "inputs": {
                    "contract": {"use": "first", "output": "contract", "inputs": {"name": "M"}}
                },
            }
        },
    }
    sub, inline = _both(plan, TemplateCatalog(templates=(CONTRACTS, owner, first)))
    assert _selects(sub) == 5
    assert _selects(inline) == 1
    assert _answers(inline) == _answers(sub)
    assert len(_answers(inline)) == 1


@pytest.mark.parametrize(
    "select",
    [
        "SELECT DISTINCT ?account WHERE { ?account <https://example.org/onto#name> $name }",
        "SELECT REDUCED ?account WHERE { ?account <https://example.org/onto#name> $name }",
        "SELECT ?account WHERE { ?account <https://example.org/onto#name> $name } LIMIT 1",
        "SELECT ?account WHERE { ?account <https://example.org/onto#name> $name } "
        "ORDER BY ?account",
        "SELECT ?account WHERE { ?account <https://example.org/onto#name> $name } OFFSET 1",
        "SELECT ?account WHERE { ?account <https://example.org/onto#name> $name } "
        "GROUP BY ?account",
        "SELECT ?account WHERE { ?account <https://example.org/onto#name> $name } "
        "GROUP BY ?account HAVING (COUNT(*) > 0)",
        "SELECT ?account WHERE { ?account <https://example.org/onto#name> $name "
        "OPTIONAL { ?account <https://example.org/onto#v> ?v } }",
        "SELECT ?account WHERE { ?a <https://example.org/onto#name> $name BIND(?a AS ?account) }",
        "SELECT (?a AS ?account) WHERE { ?a <https://example.org/onto#name> $name }",
        "SELECT * WHERE { ?account <https://example.org/onto#name> $name }",
    ],
    ids=[
        "distinct",
        "reduced",
        "limit",
        "order",
        "offset",
        "group",
        "having",
        "nested-group",
        "bind",
        "expression",
        "star",
    ],
)
def test_an_inner_template_that_is_not_flat_stays_a_sub_query(select: str) -> None:
    inner = _t(
        "inner",
        select,
        _p("name", datatype=XSD.string),
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
    )
    plan = {
        "use": "contracts",
        "inputs": {"acct": {"use": "inner", "inputs": {"name": "N"}, "output": "account"}},
    }
    sub, inline = _both(plan, TemplateCatalog(templates=(CONTRACTS, inner)))
    assert inline == sub
    assert _selects(inline) == 3


@pytest.mark.parametrize(
    "projection", ["*", "(COUNT(DISTINCT *) AS ?n)"], ids=["star", "count-distinct-star"]
)
def test_an_outer_template_that_projects_a_star_keeps_the_sub_query(projection: str) -> None:
    # Its star would see the inlined template's own variables.
    outer = _t(
        "outer",
        f"SELECT {projection} WHERE {{ ?c <https://example.org/onto#account> $acct }}",
        _p("acct", class_iri=ACCOUNT),
    )
    plan = {
        "use": "outer",
        "inputs": {"acct": {"use": "byName", "inputs": {"name": "N"}, "output": "account"}},
    }
    sub, inline = _both(plan, TemplateCatalog(templates=(outer, BY_NAME)))
    assert inline == sub
    assert _selects(inline) == 3


def test_an_inner_template_ending_in_a_comment_keeps_the_patterns_that_follow() -> None:
    # No dot before the comment: the dot the inliner adds must not land in it
    # (render() drops comments; this holds it to that).
    inner = _t(
        "commented",
        "SELECT ?account WHERE {\n  ?account <https://example.org/onto#name> $name # by name\n}",
        _p("name", datatype=XSD.string),
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
    )
    plan = {
        "use": "contracts",
        "inputs": {"acct": {"use": "commented", "inputs": {"name": "N"}, "output": "account"}},
    }
    sub, inline = _both(plan, TemplateCatalog(templates=(CONTRACTS, inner)))
    assert _selects(inline) == 1
    assert _answers(inline) == _answers(sub)
    assert len(_answers(inline)) == 2
