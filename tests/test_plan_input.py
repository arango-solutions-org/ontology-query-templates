"""What ``Plan.from_dict`` accepts, and that bad input raises ``TemplateError``."""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import URIRef
from rdflib.namespace import XSD

from ontology_query_templates import Parameter, Plan, QueryTemplate, TemplateError, check_template
from ontology_query_templates.fill import blank_term

TQ_NS = "https://arango.ai/ns/ontology-query-templates#"


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({"use": "t", "input": {"a": 1}}, "'input'"),
        ({"use": "t", "inputs": {"a": {"use": "u", "outputs": "x"}}}, "'outputs'"),
        ({"use": "t", "value": 1}, "'value'"),
        ({"value": 1, "output": "x"}, "'output'"),
        ({"use": "t", 3: "x"}, "3"),
    ],
)
def test_an_unknown_key_is_refused(data: dict[Any, Any], key: str) -> None:
    with pytest.raises(TemplateError, match=f"unknown key in plan node: {key}"):
        Plan.from_dict(data)


def test_the_known_keys_are_read() -> None:
    plan = Plan.from_dict(
        {
            "use": "t",
            "inputs": {"a": {"use": "u", "inputs": None, "output": "x"}, "b": {"value": 2}},
        }
    )
    a, b = plan.root.inputs["a"], plan.root.inputs["b"]
    assert (a.use, a.inputs, a.output) == ("u", {}, "x")
    assert b.value == 2


def test_names_are_read_as_the_listing_writes_them() -> None:
    """``describe_templates`` lists inputs as ``$name`` and columns as ``?item``."""
    signed = {"$a": {"use": "u", "inputs": {"$b": "$5"}, "output": "?x"}, "$c": {"value": "?"}}
    bare = {"a": {"use": "u", "inputs": {"b": "$5"}, "output": "x"}, "c": {"value": "?"}}
    assert Plan.from_dict({"use": "t", "inputs": signed}) == Plan.from_dict(
        {"use": "t", "inputs": bare}
    )


def test_only_the_sign_the_listing_writes_is_dropped() -> None:
    plan = Plan.from_dict(
        {"use": "t", "inputs": {"$$a": 1, "?b": {"use": "u", "output": "$x"}, 3: 1}}
    )
    assert set(plan.root.inputs) == {"$a", "?b", 3}
    assert plan.root.inputs["?b"].output == "$x"


@pytest.mark.parametrize("inputs", [{"a": 1, "$a": 2}, {"$a": 1, "a": 1}])
def test_an_input_given_with_and_without_the_sign_is_refused(inputs: dict[str, int]) -> None:
    with pytest.raises(TemplateError, match="input 'a' is given twice"):
        Plan.from_dict({"use": "t", "inputs": inputs})


@pytest.mark.parametrize("inputs", [[], "", 0, False, [1]])
def test_inputs_must_be_an_object(inputs: object) -> None:
    with pytest.raises(TemplateError, match="'inputs' must be an object"):
        Plan.from_dict({"use": "t", "inputs": inputs})


def test_a_plan_nested_too_deeply_is_refused() -> None:
    data: dict[str, Any] = {"use": "t"}
    for _ in range(100_000):
        data = {"use": "t", "inputs": {"a": data}}
    with pytest.raises(TemplateError, match="nested too deeply"):
        Plan.from_dict(data)
    while data.get("inputs"):  # take it apart: freeing it whole would recurse
        data = data["inputs"].pop("a")


def test_a_template_nested_too_deeply_is_refused() -> None:
    select = "SELECT ?x WHERE " + "{" * 2000 + " ?x ?p ?o " + "}" * 2000
    tmpl = QueryTemplate(iri=URIRef(TQ_NS + "t"), local_name="t", select=select)
    with pytest.raises(TemplateError, match="nested too deeply"):
        check_template(tmpl)


@pytest.mark.parametrize(
    "blank",
    [{"datatype": XSD.integer}, {"datatype": XSD.string}, {"class_iri": URIRef("http://e/A")}],
    ids=["integer", "string", "class"],
)
def test_an_integer_with_too_many_digits_is_refused(blank: dict[str, URIRef]) -> None:
    param = Parameter(path=URIRef(TQ_NS + "v"), name="v", **blank)
    with pytest.raises(TemplateError, match="too many digits"):
        blank_term("t", param, 10**5000)
