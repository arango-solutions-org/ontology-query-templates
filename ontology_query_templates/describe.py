"""Summaries of templates for a model prompt."""

from __future__ import annotations

from rdflib import URIRef

from ontology_query_templates.model import (
    Parameter,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
)
from ontology_query_templates.namespace import local_name


def describe_templates(
    catalog: TemplateCatalog,
    *,
    limit: int | None = None,
) -> str:
    """Return a compact description of templates for a prompt, two lines each.

    It holds each template's name, description, inputs, result columns and
    example questions, and reads no data source. Descriptions and examples are
    included as their author wrote them, except that line breaks become spaces,
    so one template cannot look like two. They may name real things, and to a
    model they are part of the prompt: review templates from a source you do
    not trust before describing them.
    """
    templates = catalog.templates if limit is None else catalog.templates[:limit]
    return "\n".join(_one(tmpl) for tmpl in templates)


def _one(tmpl: QueryTemplate) -> str:
    params = ", ".join(_param(p) for p in tmpl.parameters) or "(none)"
    returns = ", ".join(_ret(r) for r in tmpl.returns) or "(none)"
    head = f"{tmpl.local_name}: {tmpl.description or '(no description)'}"
    body = f"inputs: {params}; returns: {returns}"
    if tmpl.examples:
        body += f"; e.g. {'; '.join(tmpl.examples)}"
    return f"- {_one_line(head)}\n  {_one_line(body)}"


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _param(p: Parameter) -> str:
    opt = "?" if p.optional else ""
    return f"${p.name}{opt}:{_kind(p.class_iri, p.datatype)}"


def _ret(r: ReturnColumn) -> str:
    return f"?{r.var}:{_kind(r.class_iri, r.datatype)}"


def _kind(class_iri: URIRef | None, datatype: URIRef | None) -> str:
    iri = class_iri if class_iri is not None else datatype
    return "any" if iri is None else local_name(iri) or "any"
