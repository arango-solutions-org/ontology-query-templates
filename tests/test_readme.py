"""The README's examples run as written (issue #1, item 4)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from rdflib import Graph
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates import Plan, check_template, compile_plan, load_templates

README = Path(__file__).resolve().parent.parent / "README.md"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "account_contracts.ttl"


def _blocks(language: str) -> list[str]:
    text = README.read_text(encoding="utf-8")
    return re.findall(rf"```{language}\n(.*?)```", text, re.S)


def test_readme_turtle_example_checks_and_compiles() -> None:
    blocks = _blocks("turtle")
    assert blocks, "README has no turtle example"
    catalog = load_templates(Graph().parse(data=blocks[0], format="turtle"))
    tmpl = catalog.get("accountByName")
    check_template(tmpl)
    prepareQuery(tmpl.sparql)
    compiled = compile_plan(
        Plan.from_dict({"use": "accountByName", "inputs": {"name": "Northwind"}}), catalog
    )
    prepareQuery(compiled.sparql)


def test_readme_python_examples_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "templates.ttl").write_text(_blocks("turtle")[0], encoding="utf-8")
    (tmp_path / "ontology.ttl").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    plan_example, defaults_example = _blocks("python")

    exec(plan_example, {})
    compiled = capsys.readouterr().out
    prepareQuery(compiled)
    assert '"Northwind"' in compiled

    exec(defaults_example, {})
    described = capsys.readouterr().out
    assert "accountByName" in described
    assert "usageToAccountViaAccountId" in described
