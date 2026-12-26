"""``load_templates`` refuses a template it would otherwise have to guess about."""

from __future__ import annotations

import pytest
from rdflib import Graph

from ontology_query_templates import QueryTemplate, TemplateError, load_templates

SELECT = 'sh:select "SELECT ?x WHERE { ?x ?p $v }"'


def _load(body: str) -> QueryTemplate:
    ttl = (
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        "@prefix tq: <https://arango.ai/ns/ontology-query-templates#> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
        "@prefix c: <https://example.org/onto#> .\n"
        f"tq:t a tq:QueryTemplate ; {body} ."
    )
    return load_templates(Graph().parse(data=ttl, format="turtle")).get("t")


def test_two_queries_are_refused() -> None:
    with pytest.raises(TemplateError, match="more than one sh:select"):
        _load(f'{SELECT} ; sh:select "SELECT ?y WHERE {{ ?y ?p $v }}"')


@pytest.mark.parametrize(
    ("blank", "message"),
    [
        ("sh:path tq:v, tq:w ; sh:datatype xsd:string", "sh:path has 2 values"),
        ("sh:path tq:v ; sh:datatype xsd:string, xsd:date", "sh:datatype has 2 values"),
        ("sh:path tq:v ; sh:class c:A, c:B", "sh:class has 2 values"),
        ("sh:path tq:v ; sh:class c:A ; sh:optional true, false", "sh:optional has 2 values"),
        ('sh:path tq:v ; sh:class "c:A"', "sh:class must be a URI"),
        ('sh:path tq:v ; sh:datatype "xsd:string"', "sh:datatype must be a URI"),
        ("sh:datatype xsd:string", "missing sh:path"),
    ],
)
def test_a_blank_that_is_ambiguous_or_ill_typed_is_refused(blank: str, message: str) -> None:
    with pytest.raises(TemplateError, match=message):
        _load(f"{SELECT} ; sh:parameter [ {blank} ]")


@pytest.mark.parametrize(
    ("column", "message"),
    [
        ('tq:var "x", "y"', "tq:var has 2 values"),
        ('tq:var "x" ; sh:class c:A, c:B', "sh:class has 2 values"),
        ('tq:var "x" ; sh:class "c:A"', "sh:class must be a URI"),
        ('tq:var "x" ; sh:datatype "xsd:string"', "sh:datatype must be a URI"),
        ("sh:class c:A", "missing tq:var"),
    ],
)
def test_a_column_that_is_ambiguous_or_ill_typed_is_refused(column: str, message: str) -> None:
    with pytest.raises(TemplateError, match=message):
        _load(f"{SELECT} ; tq:returns [ {column} ]")


def test_a_description_in_two_languages_still_loads() -> None:
    tmpl = _load(f'{SELECT} ; sh:description "Find it."@en, "Finde es."@de')
    assert tmpl.description in {"Find it.", "Finde es."}


def test_types_are_read_on_blanks_and_columns() -> None:
    tmpl = _load(
        f"{SELECT} ; sh:parameter [ sh:path tq:v ; sh:datatype xsd:string ; sh:optional true ] ;"
        ' tq:returns [ tq:var "x" ; sh:class c:A ]'
    )
    assert str(tmpl.parameters[0].datatype).endswith("#string") and tmpl.parameters[0].optional
    assert str(tmpl.returns[0].class_iri) == "https://example.org/onto#A"
