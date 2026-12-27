"""Two prefixes for one namespace: valid SPARQL that rdflib does not translate."""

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
)
from ontology_query_templates._sparql_text import one_prefix_per_namespace

E = "https://example.org/e#"
ACCOUNT = URIRef(E + "Account")
DATA = Graph().parse(
    data=f"""@prefix c: <{E}> .
    c:a1 c:name "one" . c:a2 c:name "two" .
    c:k1 c:owner c:a1 ; c:size 5 . c:k2 c:owner c:a2 ; c:size 7 .""",
    format="turtle",
)


def _by_name(select: str, *prefixes: tuple[str, str]) -> QueryTemplate:
    return QueryTemplate(
        iri=URIRef(E + "byName"),
        local_name="byName",
        select=select,
        parameters=(Parameter(URIRef(E + "name"), "name", datatype=XSD.string),),
        returns=(ReturnColumn("account", class_iri=ACCOUNT),),
        prefixes=prefixes,
    )


def _contracts(select: str, *prefixes: tuple[str, str]) -> QueryTemplate:
    return QueryTemplate(
        iri=URIRef(E + "contracts"),
        local_name="contracts",
        select=select,
        parameters=(Parameter(URIRef(E + "account"), "account", class_iri=ACCOUNT),),
        prefixes=prefixes,
    )


def _names(sparql: str) -> list[str]:
    return sorted(str(row[0]).removeprefix(E) for row in DATA.query(sparql))


CHAINED = Plan.from_dict(
    {
        "use": "contracts",
        "inputs": {"account": {"use": "byName", "inputs": {"name": "one"}, "output": "account"}},
    }
)


@pytest.mark.parametrize("inline_flat", [False, True])
@pytest.mark.parametrize("outer", ["y", "", "a.b-c"])
@pytest.mark.parametrize("declared_in", ["select", "sh:prefixes"])
def test_templates_in_a_plan_may_name_a_namespace_differently(
    declared_in: str, outer: str, inline_flat: bool
) -> None:
    def template(make, prefix: str, select: str) -> QueryTemplate:  # type: ignore[no-untyped-def]
        if declared_in == "select":
            return make(f"PREFIX {prefix}: <{E}> {select}")
        return make(select, (prefix, E))

    by_name = template(_by_name, "x", "SELECT ?account WHERE { ?account x:name $name }")
    contracts = template(
        _contracts, outer, f"SELECT ?k WHERE {{ ?k {outer}:owner $account ; {outer}:size ?n }}"
    )
    catalog = TemplateCatalog((by_name, contracts))
    compiled = compile_plan(CHAINED, catalog, inline_flat=inline_flat).sparql
    assert _names(compiled) == ["k1"]
    assert compiled.count("PREFIX") == 1


@pytest.mark.parametrize(
    "select",
    [
        f"PREFIX x: <{E}> SELECT ?account WHERE {{ ?account x:name $name }}",
        f"PREFIX x: <{E}> SELECT ?account WHERE {{ ?account c:name $name }}",
        f"PREFIX x: <{E}> SELECT ?account WHERE {{ ?account c:name $name . ?k x:owner ?account }}",
        "SELECT ?account WHERE { ?account c:name $name . ?k d:owner ?account }",
    ],
)
def test_one_template_may_name_a_namespace_twice(select: str) -> None:
    tmpl = _by_name(select, ("c", E), ("d", E))
    check_template(tmpl)
    plan = Plan.from_dict({"use": "byName", "inputs": {"name": "one"}})
    assert _names(compile_plan(plan, TemplateCatalog((tmpl,))).sparql) == ["a1"]


def test_the_prefixes_argument_may_name_a_template_s_namespace() -> None:
    tmpl = _by_name("SELECT ?account WHERE { ?account c:name $name }", ("c", E))
    plan = Plan.from_dict({"use": "byName", "inputs": {"name": "one"}})
    compiled = compile_plan(plan, TemplateCatalog((tmpl,)), prefixes={"mine": E})
    assert _names(compiled.sparql) == ["a1"]


def test_an_undeclared_prefix_is_still_refused() -> None:
    tmpl = _by_name("SELECT ?account WHERE { ?account z:name $name }", ("c", E), ("d", E))
    with pytest.raises(TemplateError, match="prefix 'z:' is not declared"):
        check_template(tmpl)


def test_a_chained_value_is_still_refused_where_it_cannot_reach() -> None:
    by_name = _by_name("SELECT ?account WHERE { ?account c:name $name }", ("c", E))
    contracts = _contracts(
        "SELECT ?k WHERE { { ?k x:owner ?o FILTER(?o = $account) } }", ("x", E), ("y", E)
    )
    with pytest.raises(TemplateError, match="cannot be filled by another template"):
        compile_plan(CHAINED, TemplateCatalog((by_name, contracts)))


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("{ ?s y:p y:q.r:s }", "{ ?s x:p x:q.r:s }"),
        ("{ ?s:p ?o }", "{ ?s x:p ?o }"),  # not the variable ?sx
        ("{ ?s ^y:p|!y:q/y:r* ?o }", "{ ?s ^x:p|!x:q/x:r* ?o }"),
        ("{ ?s y:p '1'^^y:t }", "{ ?s x:p '1'^^x:t }"),
        ("{ ?s y:p ?o FILTER(?o -y:one = 1) }", "{ ?s x:p ?o FILTER(?o -x:one = 1) }"),
        ("{ ?s y:p 1.y:s y:p 2 }", "{ ?s x:p 1.x:s x:p 2 }"),
        (r"{ ?s y:a\$v 'y:b' ; z:y _:y }", r"{ ?s x:a\$v 'y:b' ; z:y _:y }"),
        ("{ ?s <y:p> ?y }", "{ ?s <y:p> ?y }"),
    ],
)
def test_only_the_prefix_of_a_name_changes(body: str, expected: str) -> None:
    prologue = f"PREFIX x: <{E}> PREFIX y: <{E}> PREFIX : <{E}> PREFIX z: <http://z/> "
    got = one_prefix_per_namespace(f"{prologue}SELECT * {body}")
    assert got == f"PREFIX x: <{E}>\nPREFIX z: <http://z/>\nSELECT * {expected}"


def test_a_query_with_one_prefix_each_is_left_alone() -> None:
    text = f"PREFIX x: <{E}>  # mine\nPREFIX z: <http://z/> SELECT * {{ ?s x:p ?o }} # end"
    assert one_prefix_per_namespace(text) is text
