"""A value from an inner template must reach every use of the blank it fills."""

from __future__ import annotations

import pytest
from rdflib import Graph, URIRef
from rdflib.namespace import XSD

from ontology_query_templates import (
    Parameter,
    Plan,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
    TemplateError,
    check_template,
    compile_plan,
    typecheck_plan,
)

E = "https://example.org/e#"
DATA = Graph().parse(
    data=f"""@prefix c: <{E}> .
    c:a1 a c:Account ; c:name "one" . c:a2 a c:Account ; c:name "two" .
    c:k1 a c:Contract ; c:owner c:a1 ; c:part c:p1 . c:p1 c:owner c:a2 .
    c:k2 a c:Contract ; c:owner c:a2 ; c:part c:p2 .
    c:k3 a c:Contract .""",
    format="turtle",
)
CHAINED = {"use": "accountByName", "inputs": {"name": "one"}, "output": "account"}


def _catalog(where: str, after: str = "") -> TemplateCatalog:
    inner = QueryTemplate(
        iri=URIRef(E + "accountByName"),
        local_name="accountByName",
        select=f"PREFIX c: <{E}> SELECT ?account WHERE {{ ?account a c:Account ; c:name $name }}",
        parameters=(Parameter(URIRef(E + "name"), "name", datatype=XSD.string),),
        returns=(ReturnColumn("account", class_iri=URIRef(E + "Account")),),
    )
    outer = QueryTemplate(
        iri=URIRef(E + "outer"),
        local_name="outer",
        # sh:prefixes, not PREFIX: the check must read the complete query.
        prefixes=(("c", E),),
        select=f"SELECT ?k ?o WHERE {{ {where} }} {after}",
        parameters=(Parameter(URIRef(E + "v"), "v", class_iri=URIRef(E + "Account")),),
        returns=(ReturnColumn("k"),),
    )
    check_template(outer)
    return TemplateCatalog((inner, outer))


def _plan(value: object) -> Plan:
    return Plan.from_dict({"use": "outer", "inputs": {"v": value}})


def _rows(sparql: str) -> list[str]:
    return sorted(repr(row) for row in DATA.query(sparql))


OUT_OF_REACH = {
    "filter in braces": "{ ?k a c:Contract ; c:owner ?o FILTER(?o = $v) }",
    "filter in union": "{ ?k c:owner ?o FILTER(?o = $v) } UNION { ?k c:part ?o }",
    "coalesce in braces": "{ ?k c:owner ?o FILTER(COALESCE(?o = $v, true)) }",
    "bind in braces": "{ ?k a c:Contract BIND(STR($v) AS ?o) }",
    "bind in optional": "?k a c:Contract OPTIONAL { ?k c:part ?p BIND(STR($v) AS ?o) }",
    "braces in optional": (
        "?k a c:Contract OPTIONAL { { ?k c:owner ?o FILTER(?o = $v) } } FILTER(!BOUND(?o))"
    ),
    "optional in braces": "{ ?k a c:Contract OPTIONAL { ?k c:owner $v } }",
    "optional in optional": "?k a c:Contract OPTIONAL { ?k c:part ?o OPTIONAL { ?o c:owner $v } }",
    "exists in braces": "{ ?k a c:Contract FILTER EXISTS { ?k c:owner $v } }",
    "braces in not exists": (
        "?k a c:Contract FILTER NOT EXISTS { { ?k c:owner ?o FILTER(?o = $v) } }"
    ),
    "one branch binds it": "{ { ?k c:owner $v } UNION { ?k c:part ?o } FILTER($v != c:a2) }",
    "only an optional binds it": "{ ?k a c:Contract OPTIONAL { ?k c:owner $v } FILTER($v != ?k) }",
    "graph": "GRAPH ?g { ?k c:owner ?o FILTER(?o = $v) }",
}


@pytest.mark.parametrize("inline_flat", [False, True])
@pytest.mark.parametrize("where", OUT_OF_REACH.values(), ids=OUT_OF_REACH.keys())
def test_a_chained_value_that_cannot_reach_the_blank_is_refused(
    where: str, inline_flat: bool
) -> None:
    catalog = _catalog(where)
    with pytest.raises(TemplateError, match=r"outer: blank \$v cannot be filled by another"):
        compile_plan(_plan(CHAINED), catalog, inline_flat=inline_flat)
    with pytest.raises(TemplateError, match="cannot be filled by another"):
        typecheck_plan(_plan(CHAINED), catalog)
    compile_plan(_plan(E + "a1"), catalog)  # a value itself is there in every group


WITHIN_REACH = {
    "pattern": "?k c:owner $v",
    "filter": "?k a c:Contract ; c:owner ?o FILTER(?o = $v)",
    "bind": "?k a c:Contract BIND(STR($v) AS ?o)",
    "pattern in braces": "{ ?k c:owner $v }",
    "pattern and filter in braces": "{ ?k c:owner $v FILTER($v != c:a2) }",
    "pattern in both branches": "{ ?k c:owner $v } UNION { ?k c:part ?o . ?o c:owner $v }",
    "pattern in one branch": "?k a c:Contract { ?k c:owner $v } UNION { ?k c:part ?o }",
    "pattern in optional": "?k a c:Contract OPTIONAL { ?k c:part ?o . ?o c:owner $v }",
    "filter in optional": "?k a c:Contract OPTIONAL { ?k c:owner ?o FILTER(?o = $v) }",
    "exists": "?k a c:Contract FILTER EXISTS { ?k c:owner $v }",
    "not exists": "?k a c:Contract FILTER NOT EXISTS { ?k c:owner $v }",
    "filter in not exists": (
        "?k a c:Contract FILTER NOT EXISTS { ?k c:owner ?p FILTER(?p = $v) }"
    ),
    "optional in exists": (
        "?k a c:Contract FILTER EXISTS { ?k c:part ?p OPTIONAL { ?p c:owner $v } }"
    ),
    "bound in braces": "?k c:owner $v { ?k a c:Contract FILTER(BOUND($v)) }",
}


@pytest.mark.parametrize("inline_flat", [False, True])
@pytest.mark.parametrize("where", WITHIN_REACH.values(), ids=WITHIN_REACH.keys())
def test_a_chained_value_gives_the_rows_the_value_itself_gives(
    where: str, inline_flat: bool
) -> None:
    catalog = _catalog(where)
    expected = _rows(compile_plan(_plan(E + "a1"), catalog).sparql)
    assert expected, "the case should return something"
    chained = compile_plan(_plan(CHAINED), catalog, inline_flat=inline_flat)
    assert _rows(chained.sparql) == expected


def test_a_chained_value_reaches_a_modifier() -> None:
    catalog = _catalog("SELECT ?k ?o WHERE { ?k c:owner ?o }", "ORDER BY DESC(?o = $v) LIMIT 1")
    compiled = compile_plan(_plan(CHAINED), catalog)
    assert _rows(compiled.sparql) == _rows(compile_plan(_plan(E + "a1"), catalog).sparql)
