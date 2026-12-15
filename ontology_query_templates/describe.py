"""Summaries of templates for a model prompt (ADR-0018 D5)."""

from __future__ import annotations

from ontology_query_templates.model import QueryTemplate, TemplateCatalog


def describe_templates(
    catalog: TemplateCatalog,
    *,
    limit: int | None = None,
) -> str:
    """Return a compact, value-free description of templates for a prompt.

    Names, types and example questions only — never sample data.
    """
    lines: list[str] = []
    templates = catalog.templates if limit is None else catalog.templates[:limit]
    for tmpl in templates:
        lines.append(_one(tmpl))
    return "\n".join(lines)


def _one(tmpl: QueryTemplate) -> str:
    params = ", ".join(_param(p) for p in tmpl.parameters) or "(none)"
    returns = ", ".join(_ret(r) for r in tmpl.returns) or "(none)"
    examples = "; ".join(tmpl.examples) if tmpl.examples else ""
    head = f"- {tmpl.local_name}: {tmpl.description or '(no description)'}"
    body = f"  inputs: {params}; returns: {returns}"
    if examples:
        body += f"; e.g. {examples}"
    return f"{head}\n{body}"


def _param(p: object) -> str:
    from ontology_query_templates.model import Parameter

    assert isinstance(p, Parameter)
    kind = _short(p.class_iri) if p.class_iri is not None else _short(p.datatype)
    opt = "?" if p.optional else ""
    return f"${p.name}{opt}:{kind}"


def _ret(r: object) -> str:
    from ontology_query_templates.model import ReturnColumn

    assert isinstance(r, ReturnColumn)
    kind = _short(r.class_iri) if r.class_iri is not None else _short(r.datatype)
    return f"?{r.var}:{kind or 'any'}"


def _short(iri: object | None) -> str:
    if iri is None:
        return "any"
    text = str(iri)
    if "#" in text:
        return text.rsplit("#", 1)[-1]
    return text.rstrip("/").rsplit("/", 1)[-1]
