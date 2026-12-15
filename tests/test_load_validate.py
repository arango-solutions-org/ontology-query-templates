from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from rdflib import Graph

from ontology_query_templates import check_template, load_templates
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
        select="SELECT ?x WHERE { ?x ?y ?z } INSERT DATA { <a> <b> <c> }",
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
