"""Refusals that no other test covers: plan types and shape, the catalog, loading."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from rdflib import RDFS, Graph, Literal, URIRef
from rdflib.namespace import XSD

from ontology_query_templates import (
    Parameter,
    Plan,
    PlanNode,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
    TemplateError,
    check_template,
    compile_plan,
    load_templates,
    typecheck_plan,
)
from ontology_query_templates.fill import blank_term

TQ_NS = "https://arango.ai/ns/ontology-query-templates#"
E = "https://example.org/e#"
ACCOUNT, PARTY, CONTRACT = (URIRef(E + n) for n in ("Account", "Party", "Contract"))


def _t(
    name: str, select: str, *params: Parameter, returns: tuple[ReturnColumn, ...] = (), **kw: Any
) -> QueryTemplate:
    return QueryTemplate(
        iri=URIRef(TQ_NS + name),
        local_name=name,
        select=select,
        parameters=params,
        returns=returns,
        **kw,
    )


def _p(name: str, **kw: Any) -> Parameter:
    return Parameter(path=URIRef(TQ_NS + name), name=name, **kw)


def _outer(**blank: Any) -> QueryTemplate:
    return _t("outer", f"SELECT ?x WHERE {{ ?x <{E}p> $v }}", _p("v", **blank))


def _inner(**column: Any) -> QueryTemplate:
    return _t(
        "inner", f"SELECT ?y WHERE {{ ?y <{E}q> 1 }}", returns=(ReturnColumn(var="y", **column),)
    )


NESTED = {"use": "outer", "inputs": {"v": {"use": "inner", "output": "y"}}}


# --- the types of a plan -----------------------------------------------------------


@pytest.mark.parametrize("run", [typecheck_plan, compile_plan], ids=["typecheck", "compile"])
@pytest.mark.parametrize(
    ("blank", "column", "message"),
    [
        ({"class_iri": ACCOUNT}, {"class_iri": CONTRACT}, "cannot fill blank wanting"),
        ({"class_iri": ACCOUNT}, {}, "has no class"),
        ({"class_iri": ACCOUNT}, {"datatype": XSD.string}, "has no class"),
        ({"datatype": XSD.string}, {"datatype": XSD.date}, "cannot fill blank wanting"),
    ],
    ids=["other-class", "untyped", "literal-for-class", "other-datatype"],
)
def test_a_column_of_the_wrong_type_does_not_fill_a_blank(
    run: Callable[..., object], blank: dict[str, URIRef], column: dict[str, URIRef], message: str
) -> None:
    catalog = TemplateCatalog((_outer(**blank), _inner(**column)))
    with pytest.raises(TemplateError, match=message):
        run(Plan.from_dict(NESTED), catalog)


def test_a_subclass_fills_a_blank_only_when_the_ontology_says_so() -> None:
    catalog = TemplateCatalog((_outer(class_iri=PARTY), _inner(class_iri=ACCOUNT)))
    plan = Plan.from_dict(NESTED)
    ontology = Graph()
    middle = URIRef(E + "Middle")
    ontology.add((ACCOUNT, RDFS.subClassOf, middle))
    with pytest.raises(TemplateError, match="cannot fill blank wanting"):
        typecheck_plan(plan, catalog, ontology=ontology)
    ontology.add((middle, RDFS.subClassOf, PARTY))
    typecheck_plan(plan, catalog, ontology=ontology)
    with pytest.raises(TemplateError, match="cannot fill blank wanting"):
        typecheck_plan(plan, catalog)


def test_a_superclass_does_not_fill_a_subclass_blank() -> None:
    catalog = TemplateCatalog((_outer(class_iri=ACCOUNT), _inner(class_iri=PARTY)))
    ontology = Graph()
    ontology.add((ACCOUNT, RDFS.subClassOf, PARTY))
    with pytest.raises(TemplateError, match="cannot fill blank wanting"):
        typecheck_plan(Plan.from_dict(NESTED), catalog, ontology=ontology)


# --- the shape of a plan -----------------------------------------------------------


@pytest.mark.parametrize(
    ("plan", "message"),
    [
        ({"use": "outer"}, "missing required input 'v'"),
        ({"use": "outer", "inputs": {"v": E + "a", "w": 1}}, "unknown input 'w'"),
        ({"use": "outer", "inputs": {"v": None}}, "needs 'use' or a literal value"),
        ({"use": "outer", "inputs": {"v": {"use": "inner"}}}, "needs 'output'"),
        ({"use": "nowhere"}, "unknown template: nowhere"),
        ({"value": 3}, "root of a plan must use a template"),
    ],
)
def test_a_malformed_plan_is_refused(plan: dict[str, Any], message: str) -> None:
    catalog = TemplateCatalog((_outer(class_iri=ACCOUNT), _inner(class_iri=ACCOUNT)))
    with pytest.raises(TemplateError, match=message):
        compile_plan(Plan.from_dict(plan), catalog)


def test_a_plan_node_without_a_template_or_value_is_refused_on_reading() -> None:
    with pytest.raises(TemplateError, match="needs 'use' or a literal value"):
        Plan.from_dict({"inputs": {}})
    with pytest.raises(TemplateError, match="'inputs' must be an object"):
        Plan.from_dict({"use": "outer", "inputs": [1]})


def _chain(length: int) -> tuple[Plan, TemplateCatalog]:
    templates = tuple(
        _t(
            f"t{i}",
            f"SELECT ?y WHERE {{ ?y <{E}p> $v }}",
            _p("v", class_iri=ACCOUNT),
            returns=(ReturnColumn(var="y", class_iri=ACCOUNT),),
        )
        for i in range(length)
    )
    node = PlanNode(use="t0", inputs={"v": PlanNode(value=E + "a")}, output="y")
    for i in range(1, length):
        node = PlanNode(use=f"t{i}", inputs={"v": node}, output="y")
    return Plan(root=node), TemplateCatalog(templates)


def test_a_plan_may_be_three_levels_deep_and_no_deeper() -> None:
    assert compile_plan(*_chain(3)).depth == 3
    with pytest.raises(TemplateError, match="deeper than 3 levels"):
        compile_plan(*_chain(4))


# --- the catalog ----------------------------------------------------------------------


def test_a_catalog_refuses_two_templates_with_one_name_or_iri() -> None:
    one = _inner()
    with pytest.raises(TemplateError, match="duplicate template IRI"):
        TemplateCatalog((one, one))
    same_name = QueryTemplate(iri=URIRef(E + "inner"), local_name="inner", select=one.select)
    with pytest.raises(TemplateError, match="duplicate template name"):
        TemplateCatalog((one, same_name))


def test_a_catalog_looks_up_by_name_and_by_iri() -> None:
    one = _inner()
    catalog = TemplateCatalog((one,))
    assert catalog.get("inner") is catalog.get(one.iri) is catalog.get(str(one.iri)) is one
    for missing in ("other", URIRef(E + "other")):
        with pytest.raises(TemplateError, match="unknown template"):
            catalog.get(missing)


# --- check_template ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tmpl", "message"),
    [
        (
            _t("t", f"SELECT ?x WHERE {{ ?x <{E}p> $v }}", _p("v", class_iri=ACCOUNT),
               _p("v", class_iri=ACCOUNT)),
            "duplicate parameter names",
        ),
        (
            _t("t", "SELECT ?x WHERE { ?x ?p ?o }",
               returns=(ReturnColumn(var="x"), ReturnColumn(var="x"))),
            "duplicate return vars",
        ),
        (_t("t", f"SELECT ?x WHERE {{ ?x <{E}p> $v }}", _p("v")), "needs sh:class or sh:datatype"),
        (
            _t("t", "SELECT ?x WHERE { ?x a c:A }", prefixes=(("c", "not an iri"),)),
            "is not an absolute IRI",
        ),
        (
            _t("t", f"SELECT ?x WHERE {{ ?x <{E}p> ?o BIND(?o AS $v) }}",
               _p("v", class_iri=ACCOUNT)),
            "assigning to blank",
        ),
    ],
    ids=["same-blank", "same-column", "untyped-blank", "bad-namespace", "assigned"],
)
def test_check_template_refuses(tmpl: QueryTemplate, message: str) -> None:
    with pytest.raises(TemplateError, match=message):
        check_template(tmpl)


# --- values ------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity")])
def test_a_decimal_that_is_not_finite_is_refused(value: Decimal) -> None:
    with pytest.raises(TemplateError, match="not a finite number"):
        blank_term("t", _p("v", datatype=XSD.decimal), value)


def test_a_literal_that_is_not_valid_for_its_datatype_is_refused() -> None:
    with pytest.raises(TemplateError, match="is not a valid"):
        blank_term("t", _p("v", datatype=XSD.date), Literal("soon", datatype=XSD.date))


# --- loading -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('sh:description "no query"', "missing .*select"),
        ("sh:select c:notText", "must be a literal"),
        ('sh:select "x" ; sh:parameter [ sh:datatype c:d ]', "missing sh:path"),
        ('sh:select "x" ; sh:parameter [ sh:path tq:v ; sh:class "c:A" ]', "sh:class must be"),
        ('sh:select "x" ; sh:parameter [ sh:path tq:v ; sh:datatype "d" ]', "sh:datatype must be"),
        ('sh:select "x" ; tq:returns [ sh:class c:A ]', "missing tq:var"),
    ],
)
def test_load_templates_refuses(body: str, message: str) -> None:
    ttl = (
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        f"@prefix tq: <{TQ_NS}> .\n@prefix c: <{E}> .\n"
        f"tq:t a tq:QueryTemplate ; {body} ."
    )
    with pytest.raises(TemplateError, match=message):
        load_templates(Graph().parse(data=ttl, format="turtle"))
