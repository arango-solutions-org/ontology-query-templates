"""Where a value from another template can reach in a query.

A value written into a query is there in every group. A value that comes from
an inner template is not: it is a variable, bound where the inner template is
joined, at the start of the outer WHERE group. SPARQL evaluates a nested group
on its own first, so there the variable is unbound unless the group's own
triple patterns bind it. A ``FILTER`` that reads it then fails, and what is
built on that failure (``NOT EXISTS``, ``OPTIONAL``, ``COALESCE``) can return
too many rows as well as too few.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from rdflib import URIRef, Variable
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue

from ontology_query_templates._sparql_text import (
    Token,
    one_prefix_per_namespace,
    render,
    significant,
)

#: The predicate of the triple that stands for "the value is bound here".
_BOUND_HERE = URIRef("urn:ontology-query-templates:bound-here")

#: Keys of an algebra node that list variables without using them.
_NOT_A_USE = frozenset({"_vars", "PV", "lazy"})


class _OutOfScope(Exception):
    """The variable is read where it may be unbound."""


def bound_here(var: str) -> str:
    """A triple pattern that marks the place an inner template would be joined."""
    return f"?{var} <{_BOUND_HERE}> ?{var} ."


def reaches_every_use(tokens: list[Token], var: str) -> bool:
    """True if a value for ``?var`` bound at the marker reaches each use of it.

    *tokens* are a complete query with :func:`bound_here` at the start of its
    WHERE group. Every row a group gives must bind the variable before an
    expression in that group reads it, or an ``OPTIONAL`` in it matches on it.
    """
    text = one_prefix_per_namespace(render(_mark_exists(tokens, var)))
    query = translateQuery(parseQuery(text))
    try:
        _binds(query.algebra, Variable(var))
    except _OutOfScope:
        return False
    return True


def _mark_exists(tokens: list[Token], var: str) -> list[Token]:
    """Mark each ``EXISTS`` group too: SPARQL puts the values of the row being
    filtered into it. Groups nested inside it are again on their own."""
    out = list(tokens)
    for i in range(len(tokens) - 1, -1, -1):
        if not tokens[i].is_keyword("EXISTS"):
            continue
        open_at = significant(tokens, i + 1)
        first = significant(tokens, open_at + 1)
        # A sub-query fills its group alone, and check_template allows no blank in one.
        if not tokens[first].is_keyword("SELECT"):
            out.insert(open_at + 1, Token("other", f" {bound_here(var)} "))
    return out


def _binds(node: CompValue, var: Variable) -> bool:
    """True if every row *node* gives binds *var*; raise if a use is out of scope."""
    if node.name == "BGP":
        return any(var in triple for triple in node.triples)
    if node.name == "Join":
        left, right = _binds(node.p1, var), _binds(node.p2, var)
        return left or right
    if node.name == "Union":
        left, right = _binds(node.p1, var), _binds(node.p2, var)
        return left and right
    if node.name == "LeftJoin":
        left, right = _binds(node.p1, var), _binds(node.p2, var)
        if not left and _uses(node.p2, var):
            # The OPTIONAL would match any value here, and only then be
            # compared with the one wanted.
            raise _OutOfScope
        _check_expression(node.expr, var, left or right)
        return left
    if node.name == "Graph":
        return _binds(node.p, var) or node.term == var
    pattern = node.get("p")
    bound = isinstance(pattern, CompValue) and _binds(pattern, var)
    for key, value in node.items():
        if key != "p" and key not in _NOT_A_USE:
            _check_expression(value, var, bound)
    return bound


def _check_expression(expr: Any, var: Variable, bound: bool) -> None:
    if not bound and _uses(expr, var):
        raise _OutOfScope
    for node in _nodes(expr):
        if isinstance(node, CompValue) and node.name in {"Builtin_EXISTS", "Builtin_NOTEXISTS"}:
            _binds(node.graph, var)


def _uses(node: Any, var: Variable) -> bool:
    return any(n == var for n in _nodes(node))


def _nodes(node: Any) -> Iterator[Any]:
    """*node* and all under it, leaving out the marker triples."""
    yield node
    if isinstance(node, CompValue):
        for key, value in node.items():
            if key not in _NOT_A_USE:
                yield from _nodes(value)
    elif isinstance(node, (list, tuple)) or type(node).__name__ == "ParseResults":
        if isinstance(node, tuple) and len(node) == 3 and node[1] == _BOUND_HERE:
            return
        for child in node:
            yield from _nodes(child)
