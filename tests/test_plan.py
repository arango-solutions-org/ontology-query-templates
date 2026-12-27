from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import XSD
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates import (
    Parameter,
    Plan,
    PlanNode,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
    check_template,
    compile_plan,
    describe_templates,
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


@pytest.mark.parametrize("outer_by_iri", [False, True])
@pytest.mark.parametrize("inner_by_iri", [False, True])
def test_plan_rejects_self_call(outer_by_iri: bool, inner_by_iri: bool) -> None:
    catalog, ontology = _setup()
    name, iri = "accountContracts", str(catalog.get("accountContracts").iri)
    plan = Plan.from_dict(
        {
            "use": iri if outer_by_iri else name,
            "inputs": {
                "account": {
                    "use": iri if inner_by_iri else name,
                    "inputs": {"account": "http://example.org/a"},
                    "output": "contract",
                }
            },
        }
    )
    with pytest.raises(TemplateError, match="cannot call itself"):
        typecheck_plan(plan, catalog, ontology=ontology)


# --- issue #1: values are written so the query parses and means the same ----

ONTO = "https://example.org/onto#"
TQ_NS = "https://arango.ai/ns/ontology-query-templates#"
ACCOUNT = URIRef(ONTO + "Account")


def _t(
    name: str,
    select: str,
    *params: Parameter,
    returns: tuple[ReturnColumn, ...] = (),
    prefixes: tuple[tuple[str, str], ...] = (),
) -> QueryTemplate:
    return QueryTemplate(
        iri=URIRef(TQ_NS + name),
        local_name=name,
        select=select,
        parameters=params,
        returns=returns,
        prefixes=prefixes,
    )


def _p(name: str, **kw: object) -> Parameter:
    return Parameter(path=URIRef(TQ_NS + name), name=name, **kw)  # type: ignore[arg-type]


BY_NAME = _t(
    "byName",
    "SELECT ?account WHERE {\n  ?account a <https://example.org/onto#Account> ;\n"
    "    <https://example.org/onto#name> $name . # find by exact name\n}",
    _p("name", datatype=XSD.string),
    returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
)


def _literals(sparql: str) -> list[Literal]:
    """Every literal in the parsed query's algebra."""
    found: list[Literal] = []

    def visit(node: object) -> None:
        if isinstance(node, Literal):
            found.append(node)
        elif isinstance(node, dict):
            for value in node.values():
                visit(value)
        elif isinstance(node, (list, tuple, set)):
            for value in node:
                visit(value)

    visit(prepareQuery(sparql).algebra)
    return found


@pytest.mark.parametrize(
    "value",
    [
        "North}wind",
        "North{wind",
        "}}} { {",
        'quote " inside',
        "back\\slash \\u0041",
        "new\nline",
        "'''",
        '"""',
        "# hash",
        "$name",
    ],
)
def test_awkward_values_compile_to_a_query_that_parses_and_keeps_them(value: str) -> None:
    catalog = TemplateCatalog(templates=(BY_NAME,))
    compiled = compile_plan(Plan.from_dict({"use": "byName", "inputs": {"name": value}}), catalog)
    assert Literal(value) in _literals(compiled.sparql)
    # The query still has its one triple pattern and the projection it had.
    algebra = prepareQuery(compiled.sparql).algebra
    assert [str(v) for v in algebra["PV"]] == ["account"]


def test_awkward_values_survive_nesting() -> None:
    contracts = _t(
        "contracts",
        "SELECT ?contract WHERE { ?contract <https://example.org/onto#account> $account }",
        _p("account", class_iri=ACCOUNT),
        returns=(ReturnColumn(var="contract"),),
    )
    catalog = TemplateCatalog(templates=(BY_NAME, contracts))
    value = 'a}"b{\\c'
    plan = Plan.from_dict(
        {
            "use": "contracts",
            "inputs": {
                "account": {"use": "byName", "inputs": {"name": value}, "output": "account"}
            },
        }
    )
    compiled = compile_plan(plan, catalog)
    assert Literal(value) in _literals(compiled.sparql)
    assert "$" not in compiled.sparql


def test_a_string_blank_keeps_an_http_value_as_a_literal() -> None:
    catalog = TemplateCatalog(templates=(BY_NAME,))
    compiled = compile_plan(
        Plan.from_dict({"use": "byName", "inputs": {"name": "https://example.org/x"}}), catalog
    )
    assert Literal("https://example.org/x") in _literals(compiled.sparql)
    assert "<https://example.org/x>" not in compiled.sparql


def test_a_class_blank_refuses_a_name_in_typecheck() -> None:
    contracts = _t(
        "contracts",
        "SELECT ?c WHERE { ?c <https://example.org/onto#account> $account }",
        _p("account", class_iri=ACCOUNT),
    )
    catalog = TemplateCatalog(templates=(contracts,))
    plan = Plan.from_dict({"use": "contracts", "inputs": {"account": "Northwind"}})
    with pytest.raises(TemplateError, match="wants an IRI"):
        typecheck_plan(plan, catalog)
    bad_iri = Plan.from_dict({"use": "contracts", "inputs": {"account": "https://e/a b"}})
    with pytest.raises(TemplateError, match="is not one"):
        compile_plan(bad_iri, catalog)


def test_a_literal_of_the_wrong_datatype_is_refused() -> None:
    dated = _t(
        "since",
        "SELECT ?c WHERE { ?c <https://example.org/onto#start> ?d FILTER(?d >= $since) }",
        _p("since", datatype=XSD.date),
    )
    catalog = TemplateCatalog(templates=(dated,))
    with pytest.raises(TemplateError, match="not a valid"):
        typecheck_plan(Plan.from_dict({"use": "since", "inputs": {"since": "soon"}}), catalog)
    with pytest.raises(TemplateError, match="got a literal of"):
        typecheck_plan(
            Plan(root=PlanNode(use="since", inputs={"since": Literal("2024-01-01")})), catalog
        )
    compiled = compile_plan(
        Plan.from_dict({"use": "since", "inputs": {"since": "2024-01-01"}}), catalog
    )
    assert Literal("2024-01-01", datatype=XSD.date) in _literals(compiled.sparql)


def test_a_datatype_blank_refuses_an_untyped_or_iri_column() -> None:
    by_label = _t(
        "byLabel",
        "SELECT ?x WHERE { ?x <http://www.w3.org/2000/01/rdf-schema#label> $label }",
        _p("label", datatype=XSD.string),
    )
    labels = _t(
        "labels",
        "SELECT ?l ?a WHERE { ?a <http://www.w3.org/2000/01/rdf-schema#label> ?l }",
        returns=(ReturnColumn(var="l"), ReturnColumn(var="a", class_iri=ACCOUNT)),
    )
    catalog = TemplateCatalog(templates=(by_label, labels))
    for output, message in (("l", "has no datatype"), ("a", "has no datatype")):
        plan = Plan.from_dict(
            {"use": "byLabel", "inputs": {"label": {"use": "labels", "output": output}}}
        )
        with pytest.raises(TemplateError, match=message):
            typecheck_plan(plan, catalog)


# --- issue #1, item 2: no blank is left unbound --------------------------------


def test_the_issue_example_is_refused_before_it_can_return_every_row() -> None:
    # A blank declared `acct` and a query written with `$acctId`.
    loose = _t(
        "loose",
        "SELECT ?c WHERE { ?c <https://example.org/onto#account> $acctId }",
        _p("acct", class_iri=ACCOUNT),
    )
    catalog = TemplateCatalog(templates=(loose,))
    plan = Plan.from_dict({"use": "loose", "inputs": {"acct": "https://example.org/a1"}})
    with pytest.raises(TemplateError, match=r"blank \$acct does not appear"):
        compile_plan(plan, catalog)


def test_a_dollar_variable_left_in_the_query_is_an_error() -> None:
    from ontology_query_templates.plan import _compile_node, _CompileContext

    # Bypass check_template to reach the compile-time guard itself.
    loose = _t(
        "loose",
        "SELECT ?c WHERE { ?c <https://example.org/onto#account> $acct ; ?p $acctId }",
        _p("acct", class_iri=ACCOUNT),
    )
    catalog = TemplateCatalog(templates=(loose,))
    node = PlanNode(use="loose", inputs={"acct": PlanNode(value="https://example.org/a1")})
    with pytest.raises(TemplateError, match=r"blank \$acctId is not filled"):
        _compile_node(node, catalog, _CompileContext(), depth=1)


def test_an_unfilled_optional_blank_becomes_a_free_variable() -> None:
    opt = _t(
        "opt",
        "SELECT ?c WHERE { ?c <https://example.org/onto#account> $acct }",
        _p("acct", class_iri=ACCOUNT, optional=True),
    )
    compiled = compile_plan(Plan.from_dict({"use": "opt"}), TemplateCatalog(templates=(opt,)))
    assert "$acct" not in compiled.sparql
    assert "?acct" in compiled.sparql


# --- composition keeps each template's meaning --------------------------------


def test_root_modifiers_and_projection_are_kept() -> None:
    top = _t(
        "top",
        "SELECT DISTINCT ?c (COUNT(?x) AS ?n) WHERE { ?c <https://example.org/onto#account> $acct ;"
        " ?p ?x } GROUP BY ?c ORDER BY DESC(?n) LIMIT 5",
        _p("acct", class_iri=ACCOUNT),
    )
    catalog = TemplateCatalog(templates=(top, BY_NAME))
    plan = Plan.from_dict(
        {
            "use": "top",
            "inputs": {"acct": {"use": "byName", "inputs": {"name": "N"}, "output": "account"}},
        }
    )
    compiled = compile_plan(plan, catalog)
    query = prepareQuery(compiled.sparql)
    assert [str(v) for v in query.algebra["PV"]] == ["c", "n"]
    assert "LIMIT 5" in compiled.sparql and "DISTINCT" in compiled.sparql


def test_only_the_output_column_leaves_an_inner_template() -> None:
    # The inner template also returns ?value; the outer has its own ?value.
    inner = _t(
        "inner",
        "SELECT ?account ?value WHERE { ?account <https://example.org/onto#v> ?value }",
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT), ReturnColumn(var="value")),
    )
    outer = _t(
        "outer",
        "SELECT ?value WHERE { ?c <https://example.org/onto#account> $acct ;"
        " <https://example.org/onto#w> ?value }",
        _p("acct", class_iri=ACCOUNT),
    )
    catalog = TemplateCatalog(templates=(inner, outer))
    plan = Plan.from_dict(
        {"use": "outer", "inputs": {"acct": {"use": "inner", "output": "account"}}}
    )
    compiled = compile_plan(plan, catalog)
    algebra = prepareQuery(compiled.sparql).algebra
    sub_projections: list[list[str]] = []

    def visit(node: object) -> None:
        if isinstance(node, dict):
            if getattr(node, "name", None) == "Project":
                sub_projections.append([str(v) for v in node["PV"]])
            for value in node.values():
                visit(value)

    visit(algebra)
    # outer projection, then the wrapper that renames the output, then inner.
    assert sub_projections[0] == ["value"]
    assert sub_projections[1] == ["oqt1_account"]


def test_a_root_whose_where_is_a_bare_sub_query_still_composes() -> None:
    # A group may not hold a sub-query beside other patterns, so the inner step
    # and the root's sub-query each get their own group.
    ordered = _t(
        "ordered",
        "SELECT ?c WHERE { SELECT ?c WHERE { ?c <https://example.org/onto#account> ?a } }"
        " ORDER BY DESC(?c = $acct)",
        _p("acct", class_iri=ACCOUNT),
    )
    catalog = TemplateCatalog(templates=(ordered, BY_NAME))
    plan = Plan.from_dict(
        {
            "use": "ordered",
            "inputs": {"acct": {"use": "byName", "inputs": {"name": "N"}, "output": "account"}},
        }
    )
    compiled = compile_plan(plan, catalog)
    assert "?oqt1_account" in compiled.sparql
    assert [str(v) for v in prepareQuery(compiled.sparql).algebra["PV"]] == ["c"]


def test_a_blank_inside_a_sub_query_is_refused_at_compile() -> None:
    nested_root = _t(
        "nestedRoot",
        "SELECT ?c WHERE { SELECT ?c WHERE { ?c <https://example.org/onto#account> $acct } }",
        _p("acct", class_iri=ACCOUNT),
    )
    plan = Plan.from_dict({"use": "nestedRoot", "inputs": {"acct": "https://example.org/a1"}})
    with pytest.raises(TemplateError, match="sub-query"):
        compile_plan(plan, TemplateCatalog(templates=(nested_root,)))


def test_prefixes_are_hoisted_and_conflicts_refused() -> None:
    uses_c = _t(
        "usesC",
        "SELECT ?c WHERE { ?c a c:Contract ; c:account $acct }",
        _p("acct", class_iri=ACCOUNT),
        prefixes=(("c", ONTO),),
    )
    inline = _t(
        "inline",
        "PREFIX c: <https://example.org/onto#>\nSELECT ?account WHERE { ?account a c:Account }",
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
    )
    plan = Plan.from_dict(
        {"use": "usesC", "inputs": {"acct": {"use": "inline", "output": "account"}}}
    )
    compiled = compile_plan(plan, TemplateCatalog(templates=(uses_c, inline)))
    assert compiled.sparql.count("PREFIX c:") == 1
    prepareQuery(compiled.sparql)

    other = _t(
        "other",
        "PREFIX c: <https://example.org/elsewhere#>\nSELECT ?account WHERE { ?account a c:A }",
        returns=(ReturnColumn(var="account", class_iri=ACCOUNT),),
    )
    plan = Plan.from_dict(
        {"use": "usesC", "inputs": {"acct": {"use": "other", "output": "account"}}}
    )
    with pytest.raises(TemplateError, match="prefix 'c' is bound to"):
        compile_plan(plan, TemplateCatalog(templates=(uses_c, other)))
    with pytest.raises(TemplateError, match="not an absolute IRI"):
        compile_plan(
            Plan.from_dict({"use": "inline"}),
            TemplateCatalog(templates=(inline,)),
            prefixes={"d": "not an iri"},
        )


def test_compile_runs_check_template() -> None:
    bad = _t("bad", "SELECT ?x WHERE { ?x ?p ?o MINUS { ?x ?p 1 } }")
    with pytest.raises(TemplateError, match="MINUS"):
        compile_plan(Plan.from_dict({"use": "bad"}), TemplateCatalog(templates=(bad,)))


def test_compile_refuses_a_forbidden_form_that_reaches_the_compiled_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Defence in depth: even if a template got past check_template, the
    # compiled query is checked again for MINUS, SERVICE and VALUES.
    import ontology_query_templates.plan as plan_module

    monkeypatch.setattr(plan_module, "check_template", lambda _t: None)
    bad = _t("bad", "SELECT ?x WHERE { ?x ?p ?o SERVICE <http://e/svc> { ?x ?p 1 } }")
    with pytest.raises(TemplateError, match="compiled plan: SERVICE"):
        compile_plan(Plan.from_dict({"use": "bad"}), TemplateCatalog(templates=(bad,)))


def test_compile_refuses_a_prefixes_argument_that_is_not_a_prefix_name() -> None:
    inline = _t("inline", "SELECT ?x WHERE { ?x ?p ?o }")
    with pytest.raises(TemplateError, match="not a valid prefix name"):
        compile_plan(
            Plan.from_dict({"use": "inline"}),
            TemplateCatalog(templates=(inline,)),
            prefixes={"d: <http://e/>\nBASE <http://e/b/>\nPREFIX e": "http://e/"},
        )


def test_a_plan_written_with_the_names_in_the_listing_compiles() -> None:
    catalog, ontology = _setup()
    listing = describe_templates(catalog)
    assert "$account:" in listing and "$name:" in listing and "?account:" in listing
    inner = {"use": "accountByName", "inputs": {"$name": "Northwind"}, "output": "?account"}
    listed = {"use": "accountContracts", "inputs": {"$account": inner}}
    bare = {
        "use": "accountContracts",
        "inputs": {
            "account": {
                "use": "accountByName",
                "inputs": {"name": "Northwind"},
                "output": "account",
            }
        },
    }
    assert compile_plan(Plan.from_dict(listed), catalog, ontology=ontology) == compile_plan(
        Plan.from_dict(bare), catalog, ontology=ontology
    )
