"""Type-check and compile typed plans that chain templates."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rdflib import RDFS, Graph, URIRef
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery

from ontology_query_templates._scope import bound_here, reaches_every_use
from ontology_query_templates._sparql_text import (
    Token,
    blank_node_labels,
    bound_is_true,
    is_iri,
    is_prefix_name,
    matching_brace,
    one_prefix_per_namespace,
    prologue,
    render,
    select_index,
    significant,
    tokenize,
    var_names,
    where_open,
)
from ontology_query_templates.fill import blank_term, sparql_term
from ontology_query_templates.model import (
    Parameter,
    Plan,
    PlanNode,
    QueryTemplate,
    TemplateCatalog,
    TemplateError,
)
from ontology_query_templates.validate import check_template, refuse_forbidden_forms

_MAX_DEPTH = 3


@dataclass(frozen=True, slots=True)
class CompiledPlan:
    """Result of compiling a plan to one SPARQL query."""

    sparql: str
    template_names: tuple[str, ...]
    depth: int


def typecheck_plan(
    plan: Plan,
    catalog: TemplateCatalog,
    *,
    ontology: Graph | None = None,
) -> None:
    """Raise :class:`TemplateError` if *plan* does not fit the catalog types.

    A blank takes an inner template's column of the same class or datatype, or,
    given *ontology* with its ``rdfs:subClassOf`` triples, of a subclass. A plan
    is at most three templates deep, and none is used inside itself.
    """
    _check_node(plan.root, catalog, ontology, depth=1, seen=set())


def compile_plan(
    plan: Plan,
    catalog: TemplateCatalog,
    *,
    ontology: Graph | None = None,
    prefixes: dict[str, str] | None = None,
    inline_flat: bool = False,
) -> CompiledPlan:
    """Type-check *plan* and compile it to one SPARQL ``SELECT``.

    Every template the plan uses must pass :func:`check_template`. The root
    template's query is kept whole (projection, modifiers and all). An inner
    template becomes a sub-query that returns only its chosen ``output``
    column, under a fresh variable name that fills the outer blank; it joins
    the outer query's WHERE group as its first member. A literal input is
    checked against the blank's type and written as an RDF term
    (:func:`ontology_query_templates.fill.sparql_term`), so values are never
    pasted in as raw text. An optional blank left unfilled becomes an
    ordinary variable; any other ``$name`` left in the query is an error.
    ``BOUND($name)`` is true when the blank is filled, by a value or by an
    inner template, so a template can test whether an optional blank was given.

    *prefixes* adds declarations to those the templates make in their query
    and with ``sh:prefixes``; one prefix bound to two namespaces is an error.
    Two prefixes bound to one namespace are written as the first of them.

    *inline_flat* joins an inner template whose query is **flat** into the
    outer WHERE group directly, instead of as a sub-query: a plain projection
    of variables (no ``DISTINCT``, ``REDUCED`` or expressions), a WHERE group
    of triple patterns and ``FILTER``s with no nested group and no ``BIND``,
    and nothing after it (no ``GROUP BY``, ``HAVING``, ``ORDER BY``, ``LIMIT``
    or ``OFFSET``). Each of its variables gets a fresh name, and its
    ``output`` column takes the name that fills the outer blank, so the
    result is the same join a sub-query gives, written as one group. A
    consumer that cannot run a sub-query across its sources can still run
    the plan. An inner template that is not flat stays a sub-query.

    A row in which an inner template has no value for its ``output`` column
    (a column from an ``OPTIONAL``, say) fills no blank and is dropped: a
    template may add ``FILTER(BOUND(...))`` to its sub-query for this. Such
    an inner template is never inlined.

    An outer template that projects ``*`` cannot take an inner template: the
    variable that joins the two would become a column of the result.
    A blank an inner template fills must be used where that value reaches: in
    the outer WHERE group itself, or in a triple pattern of a nested group. A
    plan that chains into a blank used elsewhere, such as a ``FILTER`` inside a
    ``UNION`` branch, is refused; a value given in the plan works anywhere.

    The compiled query is parsed, and checked again for ``MINUS``,
    ``SERVICE``, ``VALUES`` and ``FROM``, before it is returned.
    """
    typecheck_plan(plan, catalog, ontology=ontology)
    ctx = _CompileContext()
    for prefix, namespace in (prefixes or {}).items():
        ctx.declare(prefix, namespace, "the prefixes argument")
    ctx.inline_flat = inline_flat
    select, depth = _compile_node(plan.root, catalog, ctx, depth=1)
    sparql = one_prefix_per_namespace(f"{_prefix_block(ctx.prefixes)}{select}\n")
    try:
        tree = parseQuery(sparql)
    except Exception as exc:  # noqa: BLE001 — rdflib raises parse and bare errors
        raise TemplateError(f"compiled plan does not parse: {exc}") from exc
    refuse_forbidden_forms("compiled plan", tree)
    try:
        translateQuery(tree)
    except Exception as exc:  # noqa: BLE001 — rdflib raises bare Exception here
        raise TemplateError(f"compiled plan does not translate: {exc}") from exc
    return CompiledPlan(sparql=sparql, template_names=tuple(ctx.used), depth=depth)


def _check_node(
    node: PlanNode,
    catalog: TemplateCatalog,
    ontology: Graph | None,
    *,
    depth: int,
    seen: set[str],
) -> QueryTemplate | None:
    if node.is_literal:
        return None
    if node.use is None:
        raise TemplateError("plan node needs 'use' or a literal value")
    if depth > _MAX_DEPTH:
        raise TemplateError(f"plan deeper than {_MAX_DEPTH} levels")
    tmpl = catalog.get(node.use)
    if tmpl.local_name in seen:  # node.use may be the name or the IRI
        raise TemplateError(f"template cannot call itself: {node.use}")
    check_template(tmpl)
    next_seen = seen | {tmpl.local_name}
    param_by_name = {p.name: p for p in tmpl.parameters}
    for name, child in node.inputs.items():
        if name not in param_by_name:
            raise TemplateError(f"{tmpl.local_name}: unknown input '{name}'")
        param = param_by_name[name]
        if isinstance(child, PlanNode) and not child.is_literal:
            child_tmpl = _check_node(
                child, catalog, ontology, depth=depth + 1, seen=next_seen
            )
            assert child_tmpl is not None
            if _selects_star(tmpl):
                raise TemplateError(
                    f"{tmpl.local_name}: SELECT * would also return the variable that joins "
                    f"{child_tmpl.local_name}; list the columns to fill ${name} from a template"
                )
            _check_nested_fill(tmpl, param, child, child_tmpl, ontology)
            _check_reach(tmpl, name, set(node.inputs))
        else:
            # A literal input: the same check compile_plan applies when it
            # writes the value, so a plan that type-checks also compiles.
            blank_term(tmpl.local_name, param, _literal_value(child))
    for param in tmpl.parameters:
        if not param.optional and param.name not in node.inputs:
            raise TemplateError(f"{tmpl.local_name}: missing required input '{param.name}'")
    return tmpl


def _check_nested_fill(
    tmpl: QueryTemplate,
    param: Parameter,
    child: PlanNode,
    child_tmpl: QueryTemplate,
    ontology: Graph | None,
) -> None:
    name = param.name
    out_name = child.output
    if out_name is None:
        raise TemplateError(
            f"{child_tmpl.local_name}: nested use needs 'output' naming the column"
        )
    out_col = next((r for r in child_tmpl.returns if r.var == out_name), None)
    if out_col is None:
        raise TemplateError(f"{child_tmpl.local_name}: no return column '{out_name}'")
    if param.class_iri is not None:
        if out_col.class_iri is None:
            raise TemplateError(
                f"{child_tmpl.local_name}.{out_name} has no class; "
                f"cannot fill {tmpl.local_name}.{name}"
            )
        if not _compatible_class(out_col.class_iri, param.class_iri, ontology):
            raise TemplateError(
                f"{out_col.class_iri} cannot fill blank wanting {param.class_iri}"
            )
    if param.datatype is not None:
        if out_col.datatype is None:
            raise TemplateError(
                f"{child_tmpl.local_name}.{out_name} has no datatype; "
                f"cannot fill {tmpl.local_name}.{name}"
            )
        if param.datatype != out_col.datatype:
            raise TemplateError(
                f"datatype {out_col.datatype} cannot fill blank wanting {param.datatype}"
            )


def _selects_star(tmpl: QueryTemplate) -> bool:
    tokens = tokenize(tmpl.select)
    _declared, _has_base, body_at = prologue(tokens)
    at = significant(tokens, select_index(tokens, body_at) + 1)
    if tokens[at].is_keyword("DISTINCT") or tokens[at].is_keyword("REDUCED"):
        at = significant(tokens, at + 1)
    return tokens[at].text == "*"

def _check_reach(tmpl: QueryTemplate, name: str, filled: set[str]) -> None:
    """Raise if a value from an inner template would not reach a use of ``$name``."""
    tokens = tokenize(tmpl.sparql)
    _declared, _has_base, body_at = prologue(tokens)
    body = _join_first(bound_is_true(tokens[body_at:], filled), bound_here(name))
    try:
        reached = reaches_every_use([*tokens[:body_at], *body], name)
    except Exception as exc:  # noqa: BLE001 — rdflib raises parse and bare errors
        raise TemplateError(f"{tmpl.local_name}: cannot check blank ${name}: {exc}") from exc
    if not reached:
        raise TemplateError(
            f"{tmpl.local_name}: blank ${name} cannot be filled by another template; it is "
            "used in a nested group, such as OPTIONAL, UNION or braces, that the other "
            f"template's value does not reach. Use ${name} in the outer group, or in a "
            "triple pattern of the nested group, or give the plan a value for it"
        )


def _literal_value(child: PlanNode | Any) -> Any:
    return child.value if isinstance(child, PlanNode) else child


@dataclass(slots=True)
class _CompileContext:
    """State shared across one plan's compilation."""

    used: list[str] = field(default_factory=list)
    prefixes: dict[str, str] = field(default_factory=dict)
    inline_flat: bool = False
    _counter: int = 0

    def declare(self, prefix: str, namespace: str, source: str) -> None:
        if not is_prefix_name(prefix):
            raise TemplateError(f"prefix {prefix!r} from {source} is not a valid prefix name")
        if not is_iri(namespace):
            raise TemplateError(
                f"prefix '{prefix}' from {source} is not an absolute IRI: {namespace!r}"
            )
        known = self.prefixes.get(prefix)
        if known is not None and known != namespace:
            raise TemplateError(
                f"prefix '{prefix}' is bound to <{known}> and, by {source}, to <{namespace}>"
            )
        self.prefixes[prefix] = namespace

    def fresh(self, base: str, taken: set[str]) -> str:
        while True:
            self._counter += 1
            candidate = f"oqt{self._counter}_{base}"
            if candidate not in taken:
                return candidate


def _compile_node(
    node: PlanNode,
    catalog: TemplateCatalog,
    ctx: _CompileContext,
    *,
    depth: int,
) -> tuple[str, int]:
    """Compile *node* to SELECT text without a prologue; return it and its depth."""
    if node.is_literal:
        raise TemplateError("root of a plan must use a template")
    assert node.use is not None
    tmpl = catalog.get(node.use)
    ctx.used.append(tmpl.local_name)
    for prefix, namespace in tmpl.prefixes:
        ctx.declare(prefix, namespace, f"{tmpl.local_name} (sh:prefixes)")
    tokens = tokenize(tmpl.select)
    declared, _has_base, body_at = prologue(tokens)
    for prefix, namespace in declared.items():
        ctx.declare(prefix, namespace, f"{tmpl.local_name} (PREFIX)")
    body = tokens[body_at:]
    dollar, question = var_names(body)
    taken = dollar | question
    param_by_name = {p.name: p for p in tmpl.parameters}

    # ``COUNT(DISTINCT *)`` would see an inlined template's own variables, which
    # a sub-query hides; such a template keeps sub-queries.
    select_at = select_index(tokens, body_at)
    star = any(t.text == "*" for t in tokens[select_at + 1 : where_open(tokens, select_at)])
    inline = ctx.inline_flat and not star

    max_depth = depth
    replacements: dict[str, str] = {}
    inner_blocks: list[str] = []
    labels = blank_node_labels(body)
    for name, child in node.inputs.items():
        if isinstance(child, PlanNode) and not child.is_literal:
            inner, child_depth = _compile_node(child, catalog, ctx, depth=depth + 1)
            max_depth = max(max_depth, child_depth)
            inner = _own_labels(inner, labels, ctx)
            assert child.output is not None
            fresh = ctx.fresh(child.output, taken)
            taken.add(fresh)
            bound = _always_bound(inner, child.output)
            flat = _flat_body(inner) if inline and bound else None
            if flat is not None:
                inner_blocks.append(_inlined(flat, child.output, fresh, ctx, taken))
            else:
                # A row with no value for the output would leave the outer
                # blank a free variable, which matches everything.
                group = inner if bound else f"{{ {inner} }}\nFILTER(BOUND(?{child.output}))"
                inner_blocks.append(
                    f"{{ SELECT (?{child.output} AS ?{fresh}) WHERE {{\n{group}\n}} }}"
                )
            replacements[name] = f"?{fresh}"
        else:
            term = blank_term(tmpl.local_name, param_by_name[name], _literal_value(child))
            replacements[name] = sparql_term(term)
    for param in tmpl.parameters:
        if param.optional and param.name not in replacements:
            replacements[param.name] = f"?{param.name}"

    unfilled = {p.name for p in tmpl.parameters if p.name not in node.inputs}
    filled: list[Token] = []
    for tok in bound_is_true(body, dollar - unfilled):
        if tok.is_blank:
            if tok.var_name not in replacements:
                raise TemplateError(f"{tmpl.local_name}: blank {tok.text} is not filled")
            filled.append(Token("var", replacements[tok.var_name]))
        else:
            filled.append(tok)
    if inner_blocks:
        filled = _join_first(filled, "\n".join(inner_blocks))
    return render(filled).strip(), max_depth


def _always_bound(select: str, output: str) -> bool:
    """True if every row of *select* is sure to have a value for ``?output``.

    It is when the variable stands in a pattern of the WHERE group itself:
    outside any nested group (``OPTIONAL``, ``UNION``, a sub-query) and outside
    parentheses (``FILTER``, ``BIND``, a projected expression). A query that
    may aggregate is not sure to: with no ``GROUP BY`` it has one row even when
    nothing matches. Any other query may well bind the variable too, but is
    answered ``False``.
    """
    tokens = tokenize(select)
    _declared, _has_base, body_at = prologue(tokens)
    select_at = select_index(tokens, body_at)
    open_at = where_open(tokens, select_at)
    close_at = matching_brace(tokens, open_at)
    if any(t.kind == "lparen" for t in (*tokens[select_at:open_at], *tokens[close_at:])):
        return False  # an expression in the projection or a modifier may aggregate
    if tokens[significant(tokens, open_at + 1)].is_keyword("SELECT"):
        return False  # the group is itself a sub-query
    brace = paren = 0
    for tok in tokens[open_at + 1 : close_at]:
        if tok.kind in {"lbrace", "rbrace"}:
            brace += 1 if tok.kind == "lbrace" else -1
        elif tok.kind in {"lparen", "rparen"}:
            paren += 1 if tok.kind == "lparen" else -1
        elif tok.kind == "var" and brace == paren == 0 and tok.var_name == output:
            return True
    return False


#: Words that follow a flat query's WHERE group or start a form inlining could
#: change the meaning of; with any of them the inner template stays a sub-query.
#: (VALUES needs no entry: :func:`check_template` refuses it in any template.)
_NOT_FLAT = frozenset(
    {"DISTINCT", "REDUCED", "GROUP", "HAVING", "ORDER", "LIMIT", "OFFSET", "BIND"}
)


def _flat_body(select: str) -> list[Token] | None:
    """The WHERE group's tokens, between its braces, when *select* is flat
    (see :func:`compile_plan`'s *inline_flat*); otherwise ``None``."""
    tokens = tokenize(select)
    _declared, _has_base, body_at = prologue(tokens)
    select_at = select_index(tokens, body_at)
    open_at = where_open(tokens, select_at)
    close_at = matching_brace(tokens, open_at)
    for tok in tokens[select_at + 1 : open_at]:
        if tok.kind in {"ws", "comment", "var"} or tok.is_keyword("WHERE"):
            continue
        return None  # DISTINCT, REDUCED, *, or a projected expression
    if significant(tokens, close_at + 1) < len(tokens):
        return None  # a solution modifier follows the group
    body = tokens[open_at + 1 : close_at]
    for tok in body:
        if tok.kind in {"lbrace", "rbrace"}:
            return None  # OPTIONAL, UNION, MINUS, a sub-query, EXISTS, ...
        if tok.kind == "word" and tok.text.upper() in _NOT_FLAT:
            return None
    return body


def _inlined(
    body: list[Token], output: str, fresh: str, ctx: _CompileContext, taken: set[str]
) -> str:
    """*body* with every variable renamed: *output* to *fresh*, each other to a
    new name no other part of the query uses, so the inner template's own
    variables cannot meet the outer query's."""
    names: dict[str, str] = {output: fresh}
    renamed: list[Token] = []
    for tok in body:
        if tok.kind != "var":
            renamed.append(tok)
            continue
        name = tok.var_name
        if name not in names:
            names[name] = ctx.fresh(name, taken)
            taken.add(names[name])
        renamed.append(Token("var", f"?{names[name]}"))
    # render() drops comments, so the dot added here cannot land in one.
    text = render(renamed).strip()
    # The outer group's own patterns follow: end the inlined ones with a dot.
    return f"{text.removesuffix('.').rstrip()} ."


def _own_labels(select: str, taken: set[str], ctx: _CompileContext) -> str:
    """*select* with each blank-node label in *taken* renamed, and *taken* updated.

    A label is one node throughout a query, and SPARQL allows it in one basic
    graph pattern only, so two templates that both write ``_:b`` must not share it.
    """
    tokens = tokenize(select)
    own = blank_node_labels(tokens)
    names = {label: ctx.fresh(label, taken | own) for label in sorted(own & taken)}
    taken |= own | set(names.values())
    if not names:
        return select
    return render(
        [
            Token("word", f"_:{names[t.text[2:]]}")
            if t.is_blank_node and t.text[2:] in names
            else t
            for t in tokens
        ]
    )


def _join_first(tokens: list[Token], block: str) -> list[Token]:
    """Put *block* first in the query's WHERE group, so it joins the whole group."""
    open_at = where_open(tokens, select_index(tokens))
    first = significant(tokens, open_at + 1)
    if first < len(tokens) and tokens[first].is_keyword("SELECT"):
        # The WHERE group is itself a sub-query; a group may not hold a
        # sub-query beside other patterns, so wrap it in its own group.
        close_at = matching_brace(tokens, open_at)
        return [
            *tokens[: open_at + 1],
            Token("other", f"\n{block}\n{{"),
            *tokens[open_at + 1 : close_at],
            Token("other", "\n}"),
            *tokens[close_at:],
        ]
    return [*tokens[: open_at + 1], Token("other", f"\n{block}\n"), *tokens[open_at + 1 :]]


def _compatible_class(got: URIRef, want: URIRef, ontology: Graph | None) -> bool:
    if got == want:
        return True
    if ontology is None:
        return False
    # got is a subclass of want
    stack = [got]
    seen: set[URIRef] = set()
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        if cur == want:
            return True
        for parent in ontology.objects(cur, RDFS.subClassOf):
            if isinstance(parent, URIRef):
                stack.append(parent)
    return False


def _prefix_block(prefixes: dict[str, str]) -> str:
    if not prefixes:
        return ""
    lines = [f"PREFIX {p}: <{iri}>" for p, iri in prefixes.items()]
    return "\n".join(lines) + "\n"
