"""Type-check and compile typed plans that chain templates (ADR-0018 D3)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from rdflib import RDF, RDFS, Graph, URIRef

from ontology_query_templates.model import (
    Plan,
    PlanNode,
    QueryTemplate,
    TemplateCatalog,
    TemplateError,
)

_MAX_DEPTH = 3
_PLACEHOLDER_RE = re.compile(r"\$(\w+)\b")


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

    *ontology* supplies ``rdfs:subClassOf`` for superclass fills; without it,
    only exact class matches are accepted.
    """
    _check_node(plan.root, catalog, ontology, depth=1, seen=set())


def compile_plan(
    plan: Plan,
    catalog: TemplateCatalog,
    *,
    ontology: Graph | None = None,
    prefixes: dict[str, str] | None = None,
) -> CompiledPlan:
    """Type-check *plan* and compile it to one SPARQL ``SELECT``.

    Inner templates become sub-queries; a blank filled by an inner step is
    replaced by that step's chosen output variable. Literal inputs are written
    with :meth:`rdflib.term.Literal.n3` / URI ``n3()`` so values are never
    pasted as raw text (D4).
    """
    typecheck_plan(plan, catalog, ontology=ontology)
    used: list[str] = []
    select, _projected, depth = _compile_node(plan.root, catalog, used, depth=1)
    prefix_block = _prefix_block(prefixes or {})
    sparql = f"{prefix_block}{select}\n" if prefix_block else f"{select}\n"
    return CompiledPlan(sparql=sparql, template_names=tuple(used), depth=depth)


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
    if node.use in seen:
        raise TemplateError(f"template cannot call itself: {node.use}")
    tmpl = catalog.get(node.use)
    next_seen = seen | {node.use}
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
            out_name = child.output
            if out_name is None:
                raise TemplateError(
                    f"{child_tmpl.local_name}: nested use needs 'output' naming the column"
                )
            out_col = next((r for r in child_tmpl.returns if r.var == out_name), None)
            if out_col is None:
                raise TemplateError(
                    f"{child_tmpl.local_name}: no return column '{out_name}'"
                )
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
            if param.datatype is not None and out_col.datatype is not None:
                if param.datatype != out_col.datatype:
                    raise TemplateError(
                        f"datatype {out_col.datatype} cannot fill blank wanting {param.datatype}"
                    )
        elif param.class_iri is not None and isinstance(child, PlanNode) and child.is_literal:
            # Literals fill datatype blanks; a class blank needs a nested template
            # (or a URI literal — accepted as opaque and checked at run time).
            if not isinstance(child.value, str) or not str(child.value).startswith("http"):
                raise TemplateError(
                    f"{tmpl.local_name}.{name} wants class {param.class_iri}; "
                    "pass a nested template (or an IRI string)"
                )
    for param in tmpl.parameters:
        if not param.optional and param.name not in node.inputs:
            raise TemplateError(f"{tmpl.local_name}: missing required input '{param.name}'")
    return tmpl


def _compile_node(
    node: PlanNode,
    catalog: TemplateCatalog,
    used: list[str],
    *,
    depth: int,
) -> tuple[str, tuple[str, ...], int]:
    if node.is_literal:
        raise TemplateError("root of a plan must use a template")
    assert node.use is not None
    tmpl = catalog.get(node.use)
    used.append(tmpl.local_name)
    max_depth = depth
    bindings: dict[str, str] = {}
    inner_blocks: list[str] = []

    for name, child in node.inputs.items():
        if isinstance(child, PlanNode) and not child.is_literal:
            block, _projected, child_depth = _compile_node(
                child, catalog, used, depth=depth + 1
            )
            max_depth = max(max_depth, child_depth)
            assert child.output is not None
            # Sub-query projects at least the output var; bind blank to that var.
            bindings[name] = child.output
            # Ensure the sub-query projects the output variable.
            inner_blocks.append(f"{{\n{block}\n}}")
        else:
            lit = child.value if isinstance(child, PlanNode) else child
            bindings[name] = _sparql_term(lit)

    body = _apply_bindings(tmpl.select, bindings)
    # Strip the outer SELECT ... WHERE { } from the template so we can nest it.
    inner = _where_body(body)
    projected = tuple(r.var for r in tmpl.returns) or _select_vars(tmpl.select)
    parts = inner_blocks + [inner]
    combined = "\n".join(parts)
    # Re-wrap as a SELECT projecting this template's returns.
    select_vars = " ".join(f"?{v}" for v in projected)
    wrapped = f"SELECT {select_vars} WHERE {{\n{combined}\n}}"
    return wrapped, projected, max_depth


def _apply_bindings(select: str, bindings: dict[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in bindings:
            return match.group(0)
        value = bindings[name]
        if value.startswith("?"):
            return value
        if value.startswith("<") or value.startswith('"') or value.startswith("'"):
            return value
        # Variable name without ? — treat as var.
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            return f"?{value}"
        return value

    return _PLACEHOLDER_RE.sub(repl, select)


def _where_body(select: str) -> str:
    """Return the group graph pattern inside the outermost WHERE."""
    match = re.search(r"\bWHERE\s*\{", select, re.IGNORECASE)
    if not match:
        raise TemplateError("template SELECT has no WHERE clause")
    start = match.end() - 1
    depth = 0
    for i, ch in enumerate(select[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return select[start + 1 : i].strip()
    raise TemplateError("template SELECT has unbalanced braces")


def _select_vars(select: str) -> tuple[str, ...]:
    match = re.search(r"SELECT\s+(.*?)\s+WHERE", select, re.IGNORECASE | re.DOTALL)
    if not match:
        return ()
    clause = match.group(1).strip()
    if clause == "*":
        return ()
    return tuple(v.lstrip("?") for v in re.findall(r"\?([A-Za-z_][A-Za-z0-9_]*)", clause))


def _sparql_term(value: Any) -> str:
    from rdflib import Literal

    if isinstance(value, URIRef):
        return value.n3()
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return URIRef(value).n3()
    if isinstance(value, bool):
        return Literal(value).n3()
    if isinstance(value, (int, float)):
        return Literal(value).n3()
    return Literal(value).n3()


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
        # Also follow owl:equivalentClass lightly via identity only.
        _ = RDF  # keep import used for typers; equivalence left to callers
    return False


def _prefix_block(prefixes: dict[str, str]) -> str:
    if not prefixes:
        return ""
    lines = [f"PREFIX {p}: <{iri}>" for p, iri in prefixes.items()]
    return "\n".join(lines) + "\n"
