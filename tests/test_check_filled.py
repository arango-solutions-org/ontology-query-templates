"""``check_template`` refuses a blank that stands where its value cannot go."""

from __future__ import annotations

import pytest
from rdflib import URIRef
from rdflib.namespace import XSD

from ontology_query_templates import (
    Parameter,
    Plan,
    QueryTemplate,
    TemplateCatalog,
    TemplateError,
    check_template,
    compile_plan,
)

E = "https://example.org/e#"
LITERAL = {"datatype": XSD.string}
IRI = {"class_iri": URIRef(E + "Thing")}


def _t(where: str, *, after: str = "", optional: bool = False, **kind: URIRef) -> QueryTemplate:
    return QueryTemplate(
        iri=URIRef(E + "t"),
        local_name="t",
        select=f"PREFIX c: <{E}> SELECT ?x WHERE {{ {where} }} {after}",
        parameters=(Parameter(URIRef(E + "v"), "v", optional=optional, **kind),),
        prefixes=(("d", "https://example.org/d#"),),
    )


PLACES = {
    "predicate": "?x $v ?y",
    "predicate after ;": "?x a c:T ; $v ?y",
    "graph name": "GRAPH $v { ?x ?p ?o }",
}


@pytest.mark.parametrize("optional", [False, True])
@pytest.mark.parametrize("where", PLACES.values(), ids=PLACES.keys())
def test_a_literal_blank_is_refused_where_only_an_iri_can_go(where: str, optional: bool) -> None:
    with pytest.raises(TemplateError, match=r"t: blank \$v stands where .* a literal"):
        check_template(_t(where, optional=optional, **LITERAL))
    check_template(_t(where, optional=optional, **IRI))


@pytest.mark.parametrize("kind", [LITERAL, IRI], ids=["literal", "iri"])
@pytest.mark.parametrize(
    ("where", "after"),
    [
        ("?x d:p $v", ""),
        ("?x c:p ?y FILTER(?y IN ($v, 1))", ""),
        ("?x c:p ?y FILTER(!BOUND($v) || ?y = $v)", ""),
        ("?x c:p ?y FILTER BOUND($v)", ""),
        ("?x c:p ?y BIND(CONCAT(STR($v), 'a') AS ?z)", ""),
        ("?x c:p ?y", "GROUP BY ?x HAVING(COUNT(?y) > $v) ORDER BY DESC($v)"),
        ("?x c:p '$v' ; c:q $v # $v\n", ""),
    ],
)
def test_a_template_that_checks_also_compiles(
    where: str, after: str, kind: dict[str, URIRef]
) -> None:
    tmpl = _t(where, after=after, optional=True, **kind)
    check_template(tmpl)
    for inputs in ({}, {"v": E + "a"}):
        compile_plan(Plan.from_dict({"use": "t", "inputs": inputs}), TemplateCatalog((tmpl,)))
