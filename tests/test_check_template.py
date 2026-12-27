"""check_template parses the query and applies the static rules (issue #1, items 2, 4, 5)."""

from __future__ import annotations

import pytest
from rdflib import URIRef
from rdflib.namespace import XSD

from ontology_query_templates import (
    Plan,
    QueryTemplate,
    TemplateCatalog,
    check_template,
    compile_plan,
)
from ontology_query_templates.model import Parameter, ReturnColumn, TemplateError

TQ = "https://arango.ai/ns/ontology-query-templates#"
ACCOUNT = URIRef("https://example.org/onto#Account")


def _tmpl(
    select: str,
    *params: Parameter,
    returns: tuple[ReturnColumn, ...] = (),
    prefixes: tuple[tuple[str, str], ...] = (),
) -> QueryTemplate:
    return QueryTemplate(
        iri=URIRef(TQ + "t"),
        local_name="t",
        select=select,
        parameters=params,
        returns=returns,
        prefixes=prefixes,
    )


def _blank(name: str, *, optional: bool = False) -> Parameter:
    return Parameter(path=URIRef(TQ + name), name=name, class_iri=ACCOUNT, optional=optional)


def test_a_plain_template_passes() -> None:
    check_template(_tmpl("SELECT ?x WHERE { ?x a <https://example.org/onto#Account> }"))


# --- parsing -----------------------------------------------------------------


def test_text_that_does_not_parse_is_refused() -> None:
    with pytest.raises(TemplateError, match="does not parse"):
        check_template(_tmpl("SELECT garbage {{{"))


@pytest.mark.parametrize(
    "update",
    [
        "INSERT DATA { <http://e/a> <http://e/b> <http://e/c> }",
        "DELETE WHERE { ?s ?p ?o }",
        "CLEAR ALL",
        "DROP GRAPH <http://e/g>",
    ],
)
def test_an_update_is_refused_as_not_read_only(update: str) -> None:
    with pytest.raises(TemplateError, match="read-only"):
        check_template(_tmpl(update))


def test_select_with_an_update_tacked_on_is_refused() -> None:
    with pytest.raises(TemplateError, match="does not parse"):
        check_template(
            _tmpl("SELECT ?x WHERE { ?x ?y ?z } INSERT DATA { <http://e/a> <http://e/b> 1 }")
        )


@pytest.mark.parametrize(
    "query",
    [
        "ASK { ?s ?p ?o }",
        "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
        "DESCRIBE <http://e/a>",
    ],
)
def test_other_query_forms_are_refused(query: str) -> None:
    with pytest.raises(TemplateError, match="must be a SPARQL SELECT"):
        check_template(_tmpl(query))


@pytest.mark.parametrize(
    "select",
    [
        "SELECT ?with WHERE { ?with a <http://e/Copy> }",
        'SELECT ?x WHERE { ?x <http://e/label> "Copy, then INSERT and DELETE" }',
        "SELECT ?load ?drop ?add WHERE { ?load ?drop ?add }",
    ],
)
def test_update_words_in_names_and_literals_are_not_updates(select: str) -> None:
    check_template(_tmpl(select))


# --- MINUS / SERVICE / VALUES, with or without blanks --------------------------


@pytest.mark.parametrize(
    ("select", "form"),
    [
        ("SELECT ?x WHERE { ?x ?p ?o MINUS { ?x ?p 0 } }", "MINUS"),
        ("SELECT ?x WHERE { SERVICE <http://e/sparql> { ?x ?p ?o } }", "SERVICE"),
        ("SELECT ?x WHERE { VALUES ?x { <http://e/a> } ?x ?p ?o }", "VALUES"),
        ("SELECT ?x WHERE { ?x ?p ?o } VALUES ?x { <http://e/a> }", "VALUES"),
        ("SELECT ?x FROM <http://e/g> WHERE { ?x ?p ?o }", "FROM"),
        ("SELECT ?x FROM NAMED <http://e/g> WHERE { GRAPH ?g { ?x ?p ?o } }", "FROM"),
    ],
)
def test_forbidden_forms_are_refused_without_blanks(select: str, form: str) -> None:
    with pytest.raises(TemplateError, match=form):
        check_template(_tmpl(select))


def test_forbidden_forms_are_refused_with_blanks() -> None:
    with pytest.raises(TemplateError, match="SERVICE"):
        check_template(
            _tmpl("SELECT ?x WHERE { SERVICE <http://e/sparql> { ?x ?p $acct } }", _blank("acct"))
        )


def test_forbidden_words_inside_literals_are_fine() -> None:
    check_template(_tmpl('SELECT ?x WHERE { ?x <http://e/note> "MINUS SERVICE VALUES" }'))


# --- prefixes ----------------------------------------------------------------


def test_an_undeclared_prefix_is_refused_with_a_hint() -> None:
    with pytest.raises(TemplateError, match="'c:' is not declared.*sh:prefixes.*full IRIs"):
        check_template(_tmpl("SELECT ?x WHERE { ?x a c:Account }"))


def test_rdflib_default_prefixes_are_not_assumed() -> None:
    with pytest.raises(TemplateError, match="'xsd:' is not declared"):
        check_template(_tmpl('SELECT ?x WHERE { ?x <http://e/p> "1"^^xsd:integer }'))


def test_sh_prefixes_declare_a_prefix() -> None:
    tmpl = _tmpl(
        "SELECT ?x WHERE { ?x a c:Account }", prefixes=(("c", "https://example.org/onto#"),)
    )
    check_template(tmpl)
    assert tmpl.sparql.startswith("PREFIX c: <https://example.org/onto#>\n")


def test_inline_prefix_declarations_are_accepted() -> None:
    check_template(
        _tmpl("PREFIX c: <https://example.org/onto#>\nSELECT ?x WHERE { ?x a c:Account }")
    )


def test_inline_and_sh_prefixes_must_agree() -> None:
    with pytest.raises(TemplateError, match="declared as both"):
        check_template(
            _tmpl(
                "PREFIX c: <https://example.org/one#> SELECT ?x WHERE { ?x a c:Account }",
                prefixes=(("c", "https://example.org/two#"),),
            )
        )


def test_base_is_refused() -> None:
    with pytest.raises(TemplateError, match="BASE"):
        check_template(_tmpl("BASE <http://e/> SELECT ?x WHERE { ?x a <Account> }"))


def test_codepoint_escapes_are_refused() -> None:
    with pytest.raises(TemplateError, match="codepoint escape"):
        check_template(_tmpl('SELECT ?x WHERE { ?x <http://e/p> "\\u0041" }'))


# --- blanks ------------------------------------------------------------------


def test_required_blank_must_appear_as_a_whole_name() -> None:
    with pytest.raises(TemplateError, match=r"blank \$acct does not appear"):
        check_template(_tmpl("SELECT ?x WHERE { ?x <http://e/p> $acctId }", _blank("acct")))


def test_an_undeclared_dollar_variable_is_refused() -> None:
    with pytest.raises(TemplateError, match=r"\$acctId is not a declared blank"):
        check_template(
            _tmpl(
                "SELECT ?x WHERE { ?x <http://e/p> $acct ; <http://e/q> $acctId }", _blank("acct")
            )
        )


def test_optional_blank_must_still_appear() -> None:
    with pytest.raises(TemplateError, match="does not appear"):
        check_template(_tmpl("SELECT ?x WHERE { ?x ?p ?o }", _blank("acct", optional=True)))


def test_a_blank_inside_a_literal_does_not_count() -> None:
    with pytest.raises(TemplateError, match="does not appear"):
        check_template(_tmpl('SELECT ?x WHERE { ?x <http://e/p> "$acct" }', _blank("acct")))


def test_a_blank_also_written_with_a_question_mark_is_refused() -> None:
    with pytest.raises(TemplateError, match="same variable"):
        check_template(
            _tmpl("SELECT ?x WHERE { ?x <http://e/p> $acct . ?acct ?q ?r }", _blank("acct"))
        )


def test_a_projected_blank_is_refused() -> None:
    with pytest.raises(TemplateError, match="projected"):
        check_template(_tmpl("SELECT ?x $acct WHERE { ?x <http://e/p> $acct }", _blank("acct")))


def test_a_blank_inside_a_sub_query_is_refused() -> None:
    with pytest.raises(TemplateError, match="sub-query"):
        check_template(
            _tmpl(
                "SELECT ?x WHERE { { SELECT ?x WHERE { ?x <http://e/p> $acct } } }",
                _blank("acct"),
            )
        )


def test_renaming_a_blank_with_as_is_refused() -> None:
    with pytest.raises(TemplateError, match="AS"):
        check_template(
            _tmpl("SELECT ?x WHERE { ?x <http://e/p> ?o BIND($acct AS ?y) }", _blank("acct"))
        )


@pytest.mark.parametrize(
    ("modifier", "clause"),
    [
        ("GROUP BY $acct", "GROUP BY"),
        ("GROUP BY ?x $acct", "GROUP BY"),
        ("ORDER BY $acct", "ORDER BY"),
        ("order by DESC(?x) $acct LIMIT 5", "ORDER BY"),
        ("GROUP BY ?x HAVING(COUNT(?o) > 1) ORDER BY $acct", "ORDER BY"),
    ],
)
def test_a_blank_that_is_a_group_or_order_condition_is_refused(modifier: str, clause: str) -> None:
    with pytest.raises(TemplateError, match=rf"\$acct stands alone in {clause}"):
        check_template(
            _tmpl(f"SELECT ?x WHERE {{ ?x <http://e/p> $acct, ?o }} {modifier}", _blank("acct"))
        )


@pytest.mark.parametrize(
    "modifier",
    [
        "ORDER BY DESC($acct)",
        "ORDER BY DESC(?o = $acct) ?x",
        "GROUP BY ?x (?o = $acct)",
        "GROUP BY ?x HAVING(COUNT(?o) > 1 && SAMPLE(?o) != $acct) ORDER BY ?x",
    ],
)
def test_a_blank_inside_a_modifier_expression_passes_and_compiles(modifier: str) -> None:
    tmpl = _tmpl(f"SELECT ?x WHERE {{ ?x <http://e/p> $acct, ?o }} {modifier}", _blank("acct"))
    check_template(tmpl)
    plan = Plan.from_dict({"use": "t", "inputs": {"acct": "http://e/a1"}})
    assert "<http://e/a1>" in compile_plan(plan, TemplateCatalog((tmpl,))).sparql


def test_reserved_and_invalid_blank_names_are_refused() -> None:
    with pytest.raises(TemplateError, match="reserved"):
        check_template(_tmpl("SELECT ?x WHERE { ?x <http://e/p> $this }", _blank("this")))
    with pytest.raises(TemplateError, match="not a valid SPARQL variable name"):
        check_template(_tmpl("SELECT ?x WHERE { ?x ?p ?o }", _blank("start-date")))


def test_a_blank_with_both_class_and_datatype_is_refused() -> None:
    both = Parameter(path=URIRef(TQ + "v"), name="v", class_iri=ACCOUNT, datatype=XSD.string)
    with pytest.raises(TemplateError, match="both sh:class and sh:datatype"):
        check_template(_tmpl("SELECT ?x WHERE { ?x <http://e/p> $v }", both))


@pytest.mark.parametrize(
    "select",
    [
        # `<5&&?z>` reads as an IRI to a lexer; the parser reads a comparison.
        "SELECT ?x WHERE { ?x <http://e/p> ?y FILTER(?x<5&&?z>2) }",
        # The same, hiding a variable that also appears elsewhere.
        "SELECT ?x WHERE { ?x <http://e/p> ?y FILTER(?x<5&&?y>2) }",
    ],
)
def test_a_comparison_the_text_layer_cannot_read_is_refused(select: str) -> None:
    with pytest.raises(TemplateError, match="cannot locate"):
        check_template(_tmpl(select))


def test_spaced_comparisons_and_query_string_iris_are_fine() -> None:
    check_template(_tmpl("SELECT ?x WHERE { ?x <http://e/p?a=1&b=2> ?y FILTER(?y < 5 && ?y > 2) }"))


# --- returns -----------------------------------------------------------------


def test_a_return_column_must_be_projected() -> None:
    with pytest.raises(TemplateError, match=r"\?missing is not projected"):
        check_template(
            _tmpl("SELECT ?x WHERE { ?x ?p ?o }", returns=(ReturnColumn(var="missing"),))
        )
    check_template(_tmpl("SELECT * WHERE { ?x ?p ?o }", returns=(ReturnColumn(var="x"),)))


def test_a_return_column_that_is_a_blank_is_refused_under_select_star() -> None:
    select = "SELECT * WHERE { ?x <http://e/p> $acct }"
    with pytest.raises(TemplateError, match=r"\?acct is the blank \$acct"):
        check_template(_tmpl(select, _blank("acct"), returns=(ReturnColumn(var="acct"),)))
    check_template(_tmpl(select, _blank("acct"), returns=(ReturnColumn(var="x"),)))


@pytest.mark.parametrize(
    "hidden",
    ["MINUS { ?x ?p ?o }", "SERVICE ?svc { ?x ?p ?o }", "VALUES ?x { 1 }"],
)
def test_a_form_hidden_behind_a_bare_carriage_return_is_refused(hidden: str) -> None:
    # The parser reads "# c\r ..." as one comment up to the LF, so it never
    # sees the form; the compiled query, which drops comments, would run it.
    with pytest.raises(TemplateError, match="carriage return"):
        check_template(_tmpl(f"SELECT ?x WHERE {{ ?x ?p ?o # c\r {hidden}\n}}"))


def test_a_blank_hidden_behind_a_bare_carriage_return_is_refused() -> None:
    with pytest.raises(TemplateError, match="carriage return"):
        check_template(
            _tmpl("SELECT ?x WHERE { ?x ?p ?o # c\r FILTER(?o = $acct)\n}", _blank("acct"))
        )


# --- text the check writes into the query ------------------------------------


def test_a_sh_prefixes_name_that_is_not_a_prefix_name_is_refused() -> None:
    # The name is written as "PREFIX <name>: <...>"; this one would add a
    # BASE line, which check_template refuses when it is written directly.
    smuggled = "c: <https://example.org/onto#>\nBASE <http://e/>\nPREFIX d"
    with pytest.raises(TemplateError, match="not a valid SPARQL prefix name"):
        check_template(
            _tmpl(
                "SELECT ?x WHERE { ?x a c:Account }",
                prefixes=((smuggled, "https://example.org/onto#"),),
            )
        )


@pytest.mark.parametrize(
    "param",
    [
        Parameter(
            path=URIRef(TQ + "v"),
            name="v",
            datatype=URIRef("http://e/dt> . SERVICE <http://e/svc> { ?s ?p ?o } . ?s ?p <http://e/x"),
        ),
        Parameter(path=URIRef(TQ + "v"), name="v", class_iri=URIRef("http://e/A B")),
    ],
)
def test_a_blank_type_that_is_not_an_iri_is_refused(param: Parameter) -> None:
    with pytest.raises(TemplateError, match="is not an absolute IRI"):
        check_template(_tmpl("SELECT ?s WHERE { ?s <http://e/p> $v }", param))


@pytest.mark.parametrize("in_select", [False, True])
def test_the_empty_prefix_is_declared_like_any_other(in_select: bool) -> None:
    query = "SELECT ?x WHERE { ?x :p ?o }"
    if in_select:
        check_template(_tmpl(f"PREFIX : <http://e/> {query}"))
    else:
        check_template(_tmpl(query, prefixes=(("", "http://e/"),)))
    with pytest.raises(TemplateError, match="prefix ':' is not declared"):
        check_template(_tmpl(query))
