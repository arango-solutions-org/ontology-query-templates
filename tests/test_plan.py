from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import Graph

from ontology_query_templates import (
    Plan,
    check_template,
    compile_plan,
    load_templates,
    typecheck_plan,
)
from ontology_query_templates.model import TemplateError

FIXTURE = Path(__file__).parent / "fixtures" / "account_contracts.ttl"


def _setup():
    g = Graph().parse(FIXTURE, format="turtle")
    catalog = load_templates(g)
    for tmpl in catalog.templates:
        check_template(tmpl)
    return catalog, g


def test_plan_from_proposal_typechecks_and_compiles() -> None:
    catalog, ontology = _setup()
    plan = Plan.from_dict(
        {
            "use": "accountContracts",
            "inputs": {
                "account": {
                    "use": "accountByName",
                    "inputs": {"name": "Northwind"},
                    "output": "account",
                }
            },
        }
    )
    typecheck_plan(plan, catalog, ontology=ontology)
    compiled = compile_plan(
        plan,
        catalog,
        ontology=ontology,
        prefixes={"c": "https://example.org/onto#"},
    )
    assert compiled.depth == 2
    assert compiled.template_names == ("accountContracts", "accountByName")
    assert "Northwind" in compiled.sparql
    assert "$account" not in compiled.sparql
    assert "$name" not in compiled.sparql
    assert "PREFIX c:" in compiled.sparql


def test_plan_rejects_bad_output_type() -> None:
    catalog, ontology = _setup()
    # accountByName returns Account; invent a plan that feeds it to itself wrongly
    # by asking accountContracts to fill account from a Contract column — use a
    # forged nested output name that does not exist.
    plan = Plan.from_dict(
        {
            "use": "accountContracts",
            "inputs": {
                "account": {
                    "use": "accountByName",
                    "inputs": {"name": "Northwind"},
                    "output": "missing",
                }
            },
        }
    )
    with pytest.raises(TemplateError, match="no return column"):
        typecheck_plan(plan, catalog, ontology=ontology)


def test_plan_rejects_self_call() -> None:
    catalog, ontology = _setup()
    plan = Plan.from_dict(
        {
            "use": "accountContracts",
            "inputs": {
                "account": {
                    "use": "accountContracts",
                    "inputs": {"account": "http://example.org/a"},
                    "output": "contract",
                }
            },
        }
    )
    with pytest.raises(TemplateError, match="cannot call itself"):
        typecheck_plan(plan, catalog, ontology=ontology)
