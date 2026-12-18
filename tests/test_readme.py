"""The README's template example loads, checks and compiles (issue #1, item 4)."""

from __future__ import annotations

import re
from pathlib import Path

from rdflib import Graph
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates import Plan, check_template, compile_plan, load_templates

README = Path(__file__).resolve().parent.parent / "README.md"


def test_readme_turtle_example_checks_and_compiles() -> None:
    blocks = re.findall(r"```turtle\n(.*?)```", README.read_text(encoding="utf-8"), re.S)
    assert blocks, "README has no turtle example"
    catalog = load_templates(Graph().parse(data=blocks[0], format="turtle"))
    tmpl = catalog.get("accountByName")
    check_template(tmpl)
    prepareQuery(tmpl.sparql)
    compiled = compile_plan(
        Plan.from_dict({"use": "accountByName", "inputs": {"name": "Northwind"}}), catalog
    )
    prepareQuery(compiled.sparql)
