"""The token layer keeps literals, IRIs and comments opaque (issue #1, item 1)."""

from __future__ import annotations

import pytest

from ontology_query_templates._sparql_text import (
    matching_brace,
    prologue,
    render,
    select_index,
    sub_select_spans,
    tokenize,
    var_names,
    where_open,
)
from ontology_query_templates.model import TemplateError


def test_braces_inside_literals_iris_and_comments_are_not_counted() -> None:
    text = (
        'SELECT ?x WHERE { ?x <http://e/p> "a}b{" . '
        "?x <http://e/q> '''x\n}}''' . # a } in a comment\n"
        "}"
    )
    tokens = tokenize(text)
    open_at = where_open(tokens, select_index(tokens))
    assert matching_brace(tokens, open_at) == len(tokens) - 1


def test_dollar_inside_a_literal_is_not_a_variable() -> None:
    dollar, question = var_names(tokenize('SELECT ?x WHERE { ?x <http://e/p> "costs $5" }'))
    assert dollar == set()
    assert question == {"x"}


def test_whole_variable_names() -> None:
    dollar, _ = var_names(tokenize("SELECT ?x WHERE { ?x <http://e/p> $acctId }"))
    assert dollar == {"acctId"}


def test_less_than_is_not_an_iri_when_spaced() -> None:
    _, question = var_names(
        tokenize("SELECT ?x WHERE { ?x <http://e/p> ?y FILTER(?y < 5 && ?x > 2) }")
    )
    assert question == {"x", "y"}


def test_escaped_quote_does_not_end_a_literal() -> None:
    tokens = tokenize(r'SELECT ?x WHERE { ?x <http://e/p> "a\"}" }')
    assert [t.kind for t in tokens if t.kind == "string"] == ["string"]
    open_at = where_open(tokens, select_index(tokens))
    assert matching_brace(tokens, open_at) == len(tokens) - 1


def test_unterminated_literal_is_an_error() -> None:
    with pytest.raises(TemplateError, match="unterminated"):
        tokenize('SELECT ?x WHERE { ?x <http://e/p> "open }')


def test_unbalanced_braces_is_an_error() -> None:
    tokens = tokenize("SELECT ?x WHERE { ?x ?p ?o ")
    with pytest.raises(TemplateError, match="unbalanced"):
        matching_brace(tokens, where_open(tokens, select_index(tokens)))


def test_prologue_reads_prefixes_and_base() -> None:
    tokens = tokenize("PREFIX c: <http://e/c#>\nPREFIX : <http://e/>\nSELECT ?x WHERE { ?x a c:A }")
    prefixes, has_base, at = prologue(tokens)
    assert prefixes == {"c": "http://e/c#", "": "http://e/"}
    assert not has_base
    assert tokens[at].is_keyword("SELECT")
    _, has_base, _ = prologue(tokenize("BASE <http://e/> SELECT ?x WHERE { ?x ?p ?o }"))
    assert has_base


def test_where_keyword_is_optional_and_projection_parens_are_skipped() -> None:
    tokens = tokenize("SELECT (COUNT(?x) AS ?n) { ?x ?p ?o }")
    open_at = where_open(tokens, select_index(tokens))
    assert tokens[open_at].kind == "lbrace"
    assert render(tokens[:open_at]).strip() == "SELECT (COUNT(?x) AS ?n)"


def test_sub_select_spans() -> None:
    tokens = tokenize("SELECT ?x WHERE { ?x ?p ?o { SELECT ?o WHERE { ?o ?q ?r } } }")
    spans = sub_select_spans(tokens, select_index(tokens))
    assert len(spans) == 1
    start, end = spans[0]
    assert render(tokens[start : end + 1]) == "{ SELECT ?o WHERE { ?o ?q ?r } }"


@pytest.mark.parametrize("ch", list("_~.-!$&\"'()*+,;=/?#@%"))
def test_a_backslash_escape_stays_inside_a_prefixed_name(ch: str) -> None:
    text = f"SELECT ?x WHERE {{ ?x c:a\\{ch}b ?y }}"
    tokens = tokenize(text)
    assert f"c:a\\{ch}b" in [t.text for t in tokens if t.kind == "word"]
    assert var_names(tokens) == (set(), {"x", "y"})
    assert render(tokens) == text


def test_render_drops_comments_only() -> None:
    text = 'SELECT ?x WHERE { ?x <http://e/p#frag> "#not a comment" } # comment'
    assert render(tokenize(text)) == 'SELECT ?x WHERE { ?x <http://e/p#frag> "#not a comment" } '


def test_a_comment_ended_by_a_bare_carriage_return_is_refused() -> None:
    # rdflib reads a comment on to the next LF; SPARQL ends it at CR. The
    # MINUS after the CR would be comment to the checker and query to the
    # compiled output.
    with pytest.raises(TemplateError, match="carriage return"):
        tokenize("SELECT ?x WHERE { ?x ?p ?o # c\r MINUS { ?x ?p ?o }\n}")


def test_a_comment_ended_by_crlf_or_lf_is_accepted() -> None:
    for text in (
        "SELECT ?x WHERE { ?x ?p ?o # c\r\n}",
        "SELECT ?x WHERE { ?x ?p ?o # c\n}",
        "SELECT ?x WHERE { ?x ?p ?o } # c",
    ):
        assert tokenize(text)[-1].kind in {"rbrace", "comment"}
