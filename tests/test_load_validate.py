from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from rdflib import Graph
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates import Plan, check_template, compile_plan, load_templates
from ontology_query_templates.model import TemplateError

FIXTURE = Path(__file__).parent / "fixtures" / "account_contracts.ttl"


def _catalog():
    g = Graph().parse(FIXTURE, format="turtle")
    return load_templates(g)


def test_load_templates_reads_both() -> None:
    catalog = _catalog()
    assert {t.local_name for t in catalog.templates} == {
        "accountByName",
        "accountContracts",
    }
    contracts = catalog.get("accountContracts")
    assert contracts.for_class is not None
    assert contracts.parameters[0].name == "account"
    assert contracts.returns[0].var == "contract"
    assert "Northwind" in contracts.examples[0]


def test_check_template_accepts_fixture() -> None:
    catalog = _catalog()
    for tmpl in catalog.templates:
        check_template(tmpl)


def test_check_template_rejects_update() -> None:
    catalog = _catalog()
    tmpl = replace(
        catalog.get("accountByName"),
        select="INSERT DATA { <http://e/a> <http://e/b> <http://e/c> }",
    )
    with pytest.raises(TemplateError, match="read-only"):
        check_template(tmpl)


def test_check_template_rejects_minus_with_blanks() -> None:
    catalog = _catalog()
    tmpl = replace(
        catalog.get("accountContracts"),
        select="""
      SELECT ?contract WHERE {
        ?contract a c:Contract ; c:account $account .
        MINUS { ?contract c:value 0 }
      }
    """,
    )
    with pytest.raises(TemplateError, match="MINUS"):
        check_template(tmpl)


def test_loaded_templates_are_not_approved() -> None:
    # ADR-0018 D6: only the automatic templates serve without a person's
    # approval, and the vocabulary has no term that records one yet.
    assert all(not t.approved for t in _catalog().templates)


def test_sh_prefixes_are_loaded_and_make_the_query_parse() -> None:
    tmpl = _catalog().get("accountContracts")
    assert tmpl.prefixes == (("c", "https://example.org/onto#"),)
    assert tmpl.sparql.startswith("PREFIX c: <https://example.org/onto#>\n")
    prepareQuery(tmpl.sparql)


_PREFIX_TTL = """
@prefix tq:  <https://arango.ai/ns/ontology-query-templates#> .
@prefix sh:  <http://www.w3.org/ns/shacl#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

<https://example.org/base>
    sh:declare [ sh:prefix "c" ; sh:namespace "https://example.org/c#"^^xsd:anyURI ] .
<https://example.org/main>
    owl:imports <https://example.org/base> ;
    sh:declare [ sh:prefix "d" ; sh:namespace "https://example.org/d#"^^xsd:anyURI ] .

tq:t a tq:QueryTemplate ;
    sh:prefixes <https://example.org/main> ;
    sh:select "SELECT ?x WHERE { ?x a c:A ; d:p ?y }" .
"""


def test_sh_prefixes_follow_owl_imports() -> None:
    catalog = load_templates(Graph().parse(data=_PREFIX_TTL, format="turtle"))
    tmpl = catalog.get("t")
    assert tmpl.prefixes == (("c", "https://example.org/c#"), ("d", "https://example.org/d#"))
    check_template(tmpl)


def test_one_prefix_with_two_namespaces_is_ill_formed() -> None:
    ttl = _PREFIX_TTL.replace('sh:prefix "d"', 'sh:prefix "c"')
    with pytest.raises(TemplateError, match="declared as both"):
        load_templates(Graph().parse(data=ttl, format="turtle"))


def test_sh_declare_without_a_prefix_is_refused() -> None:
    ttl = _PREFIX_TTL.replace('sh:prefix "d" ;', "")
    with pytest.raises(TemplateError, match="sh:declare needs"):
        load_templates(Graph().parse(data=ttl, format="turtle"))


def test_a_datatype_read_from_turtle_cannot_write_service_into_a_plan() -> None:
    # Turtle's \u escapes put '>' and '{' in the datatype IRI; it is written
    # after "^^" when the blank is filled, so it must be refused first.
    datatype = (
        r"http://e/dt\u003E . SERVICE \u003Chttp://e/svc\u003E "
        r"\u007B ?s ?p ?o \u007D . ?s ?p \u003Chttp://e/x"
    )
    ttl = (
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        "@prefix tq: <https://arango.ai/ns/ontology-query-templates#> .\n"
        "tq:t a tq:QueryTemplate ;\n"
        '  sh:select "SELECT ?s WHERE { ?s <http://e/p> $v }" ;\n'
        f"  sh:parameter [ sh:path tq:v ; sh:datatype <{datatype}> ] ;\n"
        '  tq:returns [ tq:var "s" ] .\n'
    )
    catalog = load_templates(Graph().parse(data=ttl, format="turtle"))
    with pytest.raises(TemplateError, match="is not an absolute IRI"):
        check_template(catalog.get("t"))
    with pytest.raises(TemplateError, match="is not an absolute IRI"):
        compile_plan(Plan.from_dict({"use": "t", "inputs": {"v": "x"}}), catalog)
