"""Static safety checks a template must pass before it serves."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from pyparsing import ParseBaseException
from rdflib import URIRef, Variable
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate
from rdflib.plugins.sparql.parserutils import CompValue

from ontology_query_templates._sparql_text import (
    CODEPOINT_ESCAPE_RE,
    VARNAME_RE,
    Token,
    bound_is_true,
    is_iri,
    is_prefix_name,
    matching_brace,
    one_prefix_per_namespace,
    prologue,
    render,
    select_index,
    significant,
    sub_select_spans,
    tokenize,
    var_names,
    where_open,
)
from ontology_query_templates.model import Parameter, QueryTemplate, TemplateError

#: SHACL 2017 reserved pre-binding names (plus the 1.2 draft additions we also refuse).
RESERVED_BLANK_NAMES = frozenset(
    {
        "this",
        "shapesGraph",
        "currentShape",
        "path",
        "PATH",
        "value",
        "message",
        "failure",
    }
)

#: Parse-tree nodes refused in any template, with or without blanks.
_FORBIDDEN_FORMS = {
    "MinusGraphPattern": "MINUS",
    "ServiceGraphPattern": "SERVICE",
    "InlineData": "VALUES",
    "ValuesClause": "VALUES",
    "DatasetClause": "FROM",
}


@dataclass(frozen=True, slots=True)
class _Parsed:
    tree: Any
    projected: frozenset[str]
    variables: frozenset[str]
    iris: frozenset[str]


def check_template(template: QueryTemplate) -> None:
    """Raise :class:`TemplateError` if *template* breaks a static rule.

    The query (``template.sparql``) must parse as one SPARQL ``SELECT``; an
    update, or text that does not parse, is refused. ``MINUS``, ``SERVICE``,
    ``VALUES`` and ``FROM`` / ``FROM NAMED`` are refused in every template.
    Every prefix used must be declared, in the query or by ``sh:prefixes``.

    Blanks are written ``$name`` and matched as whole variable names: every
    declared blank appears, every ``$name`` is a declared blank, and no blank
    is also written ``?name``, projected, renamed with ``AS`` or used inside a
    sub-query (SHACL 2017 Appendix A; a value written into the query cannot be
    returned by a sub-query). No blank stands alone as a ``GROUP BY`` or
    ``ORDER BY`` condition, where SPARQL takes a variable but not a value, and
    the query still parses with a value written in for each blank: a literal
    cannot be a predicate or a ``GRAPH`` name.
    Every ``tq:returns`` column is projected, and none is a blank.

    This checks only what the SPARQL and the blanks show. Whether a data source
    can answer the query is for the caller to check.
    """
    name = template.local_name
    _check_parameters(template)
    if CODEPOINT_ESCAPE_RE.search(template.sparql):
        raise TemplateError(
            f"{name}: sh:select uses a \\u or \\U codepoint escape; write the character itself"
        )
    try:
        tokens = tokenize(template.select)
        declared, has_base, _ = prologue(tokens)
    except TemplateError as exc:
        raise TemplateError(f"{name}: {exc}") from exc
    if has_base:
        raise TemplateError(f"{name}: BASE is not allowed; write absolute IRIs")
    _check_prefix_agreement(template, declared)
    try:
        parsed = _parse(template, declared)
    except RecursionError as exc:
        raise TemplateError(f"{name}: sh:select is nested too deeply to parse") from exc
    _check_blanks(template, tokens, parsed)
    _check_filled(template, tokens)

    ret_names = [r.var for r in template.returns]
    if len(ret_names) != len(set(ret_names)):
        raise TemplateError(f"{name}: duplicate return vars")
    blanks = {p.name for p in template.parameters}
    for var in ret_names:
        if var in blanks:
            # SELECT * projects a blank only until a value replaces it.
            raise TemplateError(
                f"{name}: return column ?{var} is the blank ${var}; "
                "a filled blank is no longer a column"
            )
        if var not in parsed.projected:
            raise TemplateError(f"{name}: return column ?{var} is not projected by sh:select")


def _check_parameters(template: QueryTemplate) -> None:
    name = template.local_name
    names = [p.name for p in template.parameters]
    if len(names) != len(set(names)):
        raise TemplateError(f"{name}: duplicate parameter names")
    for param in template.parameters:
        _check_parameter(name, param)


def _check_parameter(name: str, param: Parameter) -> None:
    if param.name in RESERVED_BLANK_NAMES:
        raise TemplateError(f"{name}: blank name '{param.name}' is reserved by SHACL")
    if VARNAME_RE.fullmatch(param.name) is None:
        raise TemplateError(
            f"{name}: blank name '{param.name}' (from sh:path {param.path}) "
            "is not a valid SPARQL variable name"
        )
    if param.class_iri is None and param.datatype is None:
        raise TemplateError(f"{name}: parameter '{param.name}' needs sh:class or sh:datatype")
    for kind, iri in (("sh:class", param.class_iri), ("sh:datatype", param.datatype)):
        # A datatype is written into the compiled query after "^^".
        if iri is not None and not is_iri(str(iri)):
            raise TemplateError(
                f"{name}: parameter '{param.name}' {kind} is not an absolute IRI: {str(iri)!r}"
            )
    if param.class_iri is not None and param.datatype is not None:
        raise TemplateError(
            f"{name}: parameter '{param.name}' declares both sh:class and sh:datatype; "
            "a blank is either an IRI or a literal"
        )


def _check_prefix_agreement(template: QueryTemplate, declared: dict[str, str]) -> None:
    for prefix, namespace in template.prefixes:
        if not is_prefix_name(prefix):
            raise TemplateError(
                f"{template.local_name}: sh:prefixes prefix {prefix!r} is not a valid "
                "SPARQL prefix name"
            )
        if not is_iri(namespace):
            raise TemplateError(
                f"{template.local_name}: sh:prefixes namespace for '{prefix}' "
                f"is not an absolute IRI: {namespace!r}"
            )
        if prefix in declared and declared[prefix] != namespace:
            raise TemplateError(
                f"{template.local_name}: prefix '{prefix}' is declared as both "
                f"<{declared[prefix]}> (in sh:select) and <{namespace}> (sh:prefixes)"
            )


def _parse(template: QueryTemplate, declared: dict[str, str]) -> _Parsed:
    name = template.local_name
    text = template.sparql
    try:
        tree = parseQuery(text)
    except ParseBaseException as exc:
        try:
            parseUpdate(text)
        except ParseBaseException:
            raise TemplateError(f"{name}: sh:select does not parse as SPARQL: {exc}") from exc
        raise TemplateError(f"{name}: template must be read-only (sh:select is an update)") from exc
    query = tree[1]
    if query.name != "SelectQuery":
        raise TemplateError(f"{name}: template must be a SPARQL SELECT (got {query.name})")

    known = set(declared) | {p for p, _ in template.prefixes}
    used: set[str] = set()
    variables: set[str] = set()
    iris: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, CompValue):
            if node.name == "pname":
                # CompValue.get() returns the key itself when there is no value.
                used.add(str(node["prefix"]) if "prefix" in node else "")
            _refuse_forbidden_form(name, node)
        elif isinstance(node, Variable):
            variables.add(str(node))
        elif isinstance(node, URIRef):
            iris.add(str(node))

    _walk(tree, visit)
    undeclared = sorted(used - known)
    if undeclared:
        shown = ", ".join(f"'{p}:'" for p in undeclared)
        raise TemplateError(
            f"{name}: prefix {shown} is not declared; declare it with sh:prefixes "
            "(sh:declare) or a PREFIX line, or write full IRIs"
        )
    try:
        # The checks above read the template's own text; only rdflib's
        # translation needs one prefix for each namespace.
        plain = one_prefix_per_namespace(text)
        algebra = translateQuery(tree if plain == text else parseQuery(plain)).algebra
    except Exception as exc:  # noqa: BLE001 — rdflib raises bare Exception here
        raise TemplateError(f"{name}: sh:select does not translate: {exc}") from exc
    projected = frozenset(str(v) for v in algebra.get("PV") or ())
    return _Parsed(
        tree=tree,
        projected=projected,
        variables=frozenset(variables),
        iris=frozenset(iris),
    )


def refuse_forbidden_forms(name: str, tree: Any) -> None:
    """Raise :class:`TemplateError` if parse tree *tree* holds MINUS, SERVICE, VALUES or FROM.

    :func:`check_template` applies this to each template; ``compile_plan``
    applies it again to the query it builds, so a form that reached the
    compiled text by any other route is still refused.
    """
    _walk(tree, lambda node: _refuse_forbidden_form(name, node))


def _refuse_forbidden_form(name: str, node: Any) -> None:
    if isinstance(node, CompValue):
        form = _FORBIDDEN_FORMS.get(node.name)
        if form is not None:
            raise TemplateError(f"{name}: {form} is not allowed in a template")


def _walk(node: Any, visit: Callable[[Any], None]) -> None:
    visit(node)
    if isinstance(node, CompValue):
        children: Iterable[Any] = node.values()
    elif isinstance(node, str):
        return
    elif isinstance(node, (list, tuple)) or type(node).__name__ == "ParseResults":
        children = node
    else:
        return
    for child in children:
        _walk(child, visit)


def _check_blanks(template: QueryTemplate, tokens: list[Token], parsed: _Parsed) -> None:
    name = template.local_name
    blanks = {p.name for p in template.parameters}
    dollar, question = var_names(tokens)

    # The text layer and the parser must read the query alike, or a blank
    # could hide where filling cannot reach it. The one lexical ambiguity in
    # SPARQL is '<': an IRI, or a comparison.
    misread_iris = {t.text[1:-1] for t in tokens if t.kind == "iri"} - parsed.iris
    misread = parsed.variables - (dollar | question)
    if misread or misread_iris:
        shown = sorted(misread) + sorted(f"<{iri}>" for iri in misread_iris)
        raise TemplateError(
            f"{name}: cannot locate {shown} in the text as the parser reads it; "
            "put spaces around '<' and '>' used as comparisons"
        )
    for var in sorted(blanks - dollar):
        raise TemplateError(f"{name}: blank ${var} does not appear in sh:select")
    for var in sorted(dollar - blanks):
        raise TemplateError(f"{name}: ${var} is not a declared blank (sh:parameter)")
    for var in sorted(blanks & question):
        raise TemplateError(
            f"{name}: ?{var} and blank ${var} are the same variable; write the blank as ${var}"
        )

    _, _, body_at = prologue(tokens)
    select_at = select_index(tokens, body_at)
    open_at = where_open(tokens, select_at)
    for tok in tokens[select_at:open_at]:
        if tok.is_blank:
            raise TemplateError(f"{name}: blank {tok.text} is projected; blanks cannot be")
    _check_modifiers(name, tokens[matching_brace(tokens, open_at) + 1 :])
    for start, end in sub_select_spans(tokens, select_at):
        for tok in tokens[start:end]:
            if tok.is_blank:
                raise TemplateError(
                    f"{name}: blank {tok.text} is used inside a sub-query (SHACL 2017)"
                )
    for i, tok in enumerate(tokens):
        if not tok.is_keyword("AS"):
            continue
        before = _previous_significant(tokens, i)
        after = significant(tokens, i + 1)
        if before is not None and tokens[before].is_blank:
            raise TemplateError(f"{name}: renaming a blank with AS is not allowed (SHACL 2017)")
        if after < len(tokens) and tokens[after].kind == "var":
            if tokens[after].var_name in blanks:
                raise TemplateError(
                    f"{name}: assigning to blank {tokens[after].text} with AS "
                    "is not allowed (SHACL 2017)"
                )


#: Stand-ins for a value: only its kind, IRI or literal, decides where it can go.
_ANY_IRI = "<urn:ontology-query-templates:any>"
_ANY_LITERAL = f'"any"^^{_ANY_IRI}'


def _check_filled(template: QueryTemplate, tokens: list[Token]) -> None:
    """Refuse a blank that stands where its kind of value cannot be written."""
    _, _, body_at = prologue(tokens)
    prefixes = "".join(f"PREFIX {p}: <{ns}>\n" for p, ns in template.prefixes)
    for param in template.parameters:
        value = _ANY_LITERAL if param.class_iri is None else _ANY_IRI
        filled = [
            Token("other", value) if tok.is_blank and tok.var_name == param.name else tok
            for tok in bound_is_true(tokens[body_at:], {param.name})
        ]
        try:
            query = prefixes + render([*tokens[:body_at], *filled])
            translateQuery(parseQuery(one_prefix_per_namespace(query)))
        except Exception as exc:  # noqa: BLE001 — rdflib raises parse and bare errors
            kind = "a literal" if param.class_iri is None else "an IRI"
            raise TemplateError(
                f"{template.local_name}: blank ${param.name} stands where SPARQL does not "
                f"take {kind}, so the filled query does not parse: {exc}"
            ) from exc


def _check_modifiers(name: str, tokens: list[Token]) -> None:
    """Refuse a blank that is itself a ``GROUP BY`` or ``ORDER BY`` condition.

    *tokens* follow the WHERE group. SPARQL takes a bare variable there but not
    a bare value, so the filled query would not parse. Inside parentheses
    (``ORDER BY DESC($v)``, ``HAVING(COUNT(?x) > $v)``) a value is fine.
    """
    clause: str | None = None
    paren = 0
    for tok in tokens:
        if tok.kind == "lparen":
            paren += 1
        elif tok.kind == "rparen":
            paren -= 1
        elif paren == 0 and tok.kind == "word":
            word = tok.text.upper()
            if word in {"GROUP", "ORDER"}:
                clause = word
            elif word in {"HAVING", "LIMIT", "OFFSET"}:
                clause = None
        elif paren == 0 and clause is not None and tok.is_blank:
            raise TemplateError(
                f"{name}: blank {tok.text} stands alone in {clause} BY; "
                "SPARQL does not take a value there"
            )


def _previous_significant(tokens: list[Token], i: int) -> int | None:
    j = i - 1
    while j >= 0 and tokens[j].kind in {"ws", "comment"}:
        j -= 1
    return j if j >= 0 else None
