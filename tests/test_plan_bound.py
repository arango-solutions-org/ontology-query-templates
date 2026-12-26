"""``BOUND($blank)``: true when the blank is filled, so an optional blank can be
tested with ``FILTER(!BOUND($v) || ?x = $v)``."""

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
    check_template,
    compile_plan,
)

E = "http://e/"
STATUS = URIRef(E + "Status")
DATA = Graph().parse(
    data="""@prefix e: <http://e/> .
    e:x1 e:status e:open ; e:note "open" . e:x2 e:status e:closed ; e:note "closed" .
    e:open e:label "Open" . e:ghost e:label "Ghost" . e:open e:is e:open .""",
    format="turtle",
)


def _t(name: str, select: str, *params: Parameter, returns: tuple[ReturnColumn, ...] = ()):
    return QueryTemplate(
        iri=URIRef(E + name), local_name=name, select=select, parameters=params, returns=returns
    )


def _status(*, optional: bool = True) -> Parameter:
    return Parameter(path=URIRef(E + "v"), name="v", class_iri=STATUS, optional=optional)


def _by_status(condition: str) -> QueryTemplate:
    return _t(
        "byStatus", f"SELECT ?x WHERE {{ ?x <http://e/status> ?s FILTER {condition} }}", _status()
    )


# ?status has no value for the label "Ghost".
FIND = _t(
    "find",
    "SELECT ?status WHERE { ?l <http://e/label> $name OPTIONAL { ?l <http://e/is> ?status } }",
    Parameter(path=URIRef(E + "name"), name="name", datatype=XSD.string),
    returns=(ReturnColumn(var="status", class_iri=STATUS),),
)


def _rows(tmpl: QueryTemplate, inputs: dict[str, object], *, inline_flat: bool = False) -> set[str]:
    check_template(tmpl)
    plan = Plan.from_dict({"use": tmpl.local_name, "inputs": inputs})
    compiled = compile_plan(plan, TemplateCatalog((tmpl, FIND)), inline_flat=inline_flat)
    return {str(row[0]).removeprefix(E) for row in DATA.query(compiled.sparql)}


@pytest.mark.parametrize(
    "condition",
    [
        "(!BOUND($v) || ?s = $v)",
        "(! bound ( $v ) || ?s = $v)",
        "(!BOUND(# the blank\n $v) || ?s = $v)",
        "(IF(BOUND($v), ?s = $v, true))",
    ],
)
def test_an_optional_blank_filters_only_when_it_is_given(condition: str) -> None:
    tmpl = _by_status(condition)
    assert _rows(tmpl, {}) == {"x1", "x2"}
    assert _rows(tmpl, {"v": E + "open"}) == {"x1"}
    assert _rows(tmpl, {"v": E + "other"}) == set()


def test_bound_without_parentheses_around_it_compiles() -> None:
    tmpl = _t(
        "bare", "SELECT ?x WHERE { ?x <http://e/status> $v FILTER BOUND($v) }", _status()
    )
    assert _rows(tmpl, {"v": E + "open"}) == {"x1"}
    assert _rows(tmpl, {}) == {"x1", "x2"}


def test_bound_in_having_and_order_by_compiles() -> None:
    tmpl = _t(
        "grouped",
        "SELECT ?x WHERE { ?x <http://e/status> ?s FILTER(?s = $v) }"
        " GROUP BY ?x HAVING BOUND($v) ORDER BY BOUND($v)",
        _status(optional=False),
    )
    assert _rows(tmpl, {"v": E + "open"}) == {"x1"}


@pytest.mark.parametrize("inline_flat", [False, True])
def test_a_blank_filled_by_an_inner_template_counts_as_bound(inline_flat: bool) -> None:
    tmpl = _by_status("(!BOUND($v) || ?s = $v)")

    def rows(label: str) -> set[str]:
        inner = {"use": "find", "inputs": {"name": label}, "output": "status"}
        return _rows(tmpl, {"v": inner}, inline_flat=inline_flat)

    assert rows("Open") == {"x1"}
    # The inner step finds a row with no status: no answer, not every answer.
    assert rows("Ghost") == set()


def test_bound_on_other_variables_and_in_text_is_left_alone() -> None:
    tmpl = _t(
        "others",
        "SELECT ?x WHERE { ?x <http://e/status> $v OPTIONAL { ?x <http://e/none> ?n }"
        ' FILTER(!BOUND(?n) && "BOUND($v)" != "") }',
        _status(),
    )
    compiled = compile_plan(
        Plan.from_dict({"use": "others", "inputs": {"v": E + "open"}}), TemplateCatalog((tmpl,))
    )
    assert "!BOUND(?n)" in compiled.sparql
    assert '"BOUND($v)"' in compiled.sparql
    assert _rows(tmpl, {"v": E + "open"}) == {"x1"}
