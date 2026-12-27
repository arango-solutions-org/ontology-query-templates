"""Joining templates keeps their own names apart: blank-node labels, and the
variable that joins them."""

from __future__ import annotations

import re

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
    compile_plan,
    typecheck_plan,
)

E = "https://example.org/e#"
ACCOUNT = URIRef(E + "Account")
DATA = Graph().parse(
    data=f"""@prefix c: <{E}> .
    c:a1 c:alias [ c:text "one" ] ; c:site [ c:city "Oslo" ] .
    c:a2 c:alias [ c:text "two" ] ; c:site [ c:city "Rome" ] .
    c:g1 c:owns c:a1 .""",
    format="turtle",
)


def _t(name: str, select: str, blank: Parameter, *returns: ReturnColumn) -> QueryTemplate:
    return QueryTemplate(
        iri=URIRef(E + name),
        local_name=name,
        select=select,
        parameters=(blank,),
        returns=returns,
        prefixes=(("c", E),),
    )


BY_ALIAS = _t(
    "byAlias",
    "SELECT ?account WHERE { ?account c:alias _:b . _:b c:text $text }",
    Parameter(URIRef(E + "text"), "text", datatype=XSD.string),
    ReturnColumn("account", class_iri=ACCOUNT),
)
CHAINED = {"use": "byAlias", "inputs": {"text": "one"}, "output": "account"}


def _outer(select: str) -> TemplateCatalog:
    blank = Parameter(URIRef(E + "account"), "account", class_iri=ACCOUNT)
    return TemplateCatalog((BY_ALIAS, _t("outer", select, blank)))


def _plan(value: object) -> Plan:
    return Plan.from_dict({"use": "outer", "inputs": {"account": value}})


def _rows(sparql: str) -> list[str]:
    return sorted(repr(row) for row in DATA.query(sparql))


@pytest.mark.parametrize("inline_flat", [False, True])
@pytest.mark.parametrize(
    "where",
    [
        "$account c:site _:b . _:b c:city ?city",
        # The name a clash would first be given is taken too.
        "$account c:site _:oqt2_b . _:oqt2_b c:city ?city . _:b c:owns $account",
    ],
)
def test_templates_do_not_share_a_blank_node_label(where: str, inline_flat: bool) -> None:
    catalog = _outer(f"SELECT ?city WHERE {{ {where} }}")
    compiled = compile_plan(_plan(CHAINED), catalog, inline_flat=inline_flat).sparql
    expected = _rows(compile_plan(_plan(E + "a1"), catalog).sparql)
    assert len(expected) == 1
    assert _rows(compiled) == expected
    # The outer template keeps its labels; the inner one's is new.
    labels = set(re.findall(r"_:\w+", compiled))
    assert len(labels) == len(set(re.findall(r"_:\w+", where))) + 1


@pytest.mark.parametrize("inline_flat", [False, True])
def test_two_inner_templates_do_not_share_a_label(inline_flat: bool) -> None:
    outer = QueryTemplate(
        iri=URIRef(E + "pair"),
        local_name="pair",
        select=f"SELECT ?g WHERE {{ ?g <{E}owns> $a . ?h <{E}owns> $b }}",
        parameters=tuple(Parameter(URIRef(E + n), n, class_iri=ACCOUNT) for n in "ab"),
    )
    plan = Plan.from_dict({"use": "pair", "inputs": {"a": CHAINED, "b": CHAINED}})
    compiled = compile_plan(plan, TemplateCatalog((outer, BY_ALIAS)), inline_flat=inline_flat)
    assert len(set(re.findall(r"_:\w+", compiled.sparql))) == 2
    assert len(_rows(compiled.sparql)) == 1


@pytest.mark.parametrize("inline_flat", [False, True])
@pytest.mark.parametrize("star", ["*", "DISTINCT *", "reduced  # all\n *"])
def test_an_outer_select_star_cannot_take_a_template(star: str, inline_flat: bool) -> None:
    catalog = _outer(f"SELECT {star} WHERE {{ $account c:site ?site }}")
    with pytest.raises(TemplateError, match=r"outer: SELECT \* would also return"):
        compile_plan(_plan(CHAINED), catalog, inline_flat=inline_flat)
    with pytest.raises(TemplateError, match="list the columns"):
        typecheck_plan(_plan(CHAINED), catalog)
    names = DATA.query(compile_plan(_plan(E + "a1"), catalog).sparql).vars
    assert [str(v) for v in names or ()] == ["site"]


def test_counting_all_rows_is_not_a_select_star() -> None:
    catalog = _outer("SELECT (COUNT(*) AS ?n) WHERE { $account c:site ?site }")
    compiled = compile_plan(_plan(CHAINED), catalog)
    assert _rows(compiled.sparql) == _rows(compile_plan(_plan(E + "a1"), catalog).sparql)
