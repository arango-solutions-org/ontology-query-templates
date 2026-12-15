"""Static safety checks a template must pass before it serves (ADR-0018 D4)."""

from __future__ import annotations

import re

from ontology_query_templates.model import QueryTemplate, TemplateError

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

_UPDATE_RE = re.compile(
    r"\b(INSERT|DELETE|LOAD|CLEAR|CREATE|DROP|MOVE|COPY|ADD|WITH)\b",
    re.IGNORECASE,
)
_MINUS_RE = re.compile(r"\bMINUS\b", re.IGNORECASE)
_SERVICE_RE = re.compile(r"\bSERVICE\b", re.IGNORECASE)
_VALUES_RE = re.compile(r"\bVALUES\b", re.IGNORECASE)
# Renaming a blank with AS: `$account AS ?x` (SHACL 2017 Appendix A).
_BLANK_AS_RE = re.compile(r"\$(\w+)\s+AS\s+\?", re.IGNORECASE)
_SELECT_RE = re.compile(r"^\s*SELECT\b", re.IGNORECASE | re.DOTALL)


def check_template(template: QueryTemplate) -> None:
    """Raise :class:`TemplateError` if *template* breaks a D4 static rule.

    Source translation and sample runs are owned by arango-sparql-py / the
    fabric; this library only checks what it can see in the SPARQL text and
    the typed blanks.
    """
    sparql = template.select
    if not _SELECT_RE.match(sparql):
        raise TemplateError(f"{template.local_name}: template must be a SPARQL SELECT")
    if _UPDATE_RE.search(sparql):
        raise TemplateError(f"{template.local_name}: template must be read-only")
    if template.parameters:
        if _MINUS_RE.search(sparql):
            raise TemplateError(
                f"{template.local_name}: MINUS is not allowed with blanks (SHACL 2017)"
            )
        if _SERVICE_RE.search(sparql):
            raise TemplateError(
                f"{template.local_name}: SERVICE is not allowed with blanks (SHACL 2017)"
            )
        if _VALUES_RE.search(sparql):
            raise TemplateError(
                f"{template.local_name}: VALUES is not allowed with blanks (SHACL 2017)"
            )
        if _BLANK_AS_RE.search(sparql):
            raise TemplateError(
                f"{template.local_name}: renaming a blank with AS is not allowed (SHACL 2017)"
            )

    names = [p.name for p in template.parameters]
    if len(names) != len(set(names)):
        raise TemplateError(f"{template.local_name}: duplicate parameter names")
    for param in template.parameters:
        if param.name in RESERVED_BLANK_NAMES:
            raise TemplateError(
                f"{template.local_name}: blank name '{param.name}' is reserved by SHACL"
            )
        if param.class_iri is None and param.datatype is None:
            raise TemplateError(
                f"{template.local_name}: parameter '{param.name}' needs sh:class or sh:datatype"
            )
        placeholder = f"${param.name}"
        if placeholder not in sparql and not param.optional:
            raise TemplateError(
                f"{template.local_name}: required blank ${param.name} does not appear in sh:select"
            )

    ret_names = [r.var for r in template.returns]
    if len(ret_names) != len(set(ret_names)):
        raise TemplateError(f"{template.local_name}: duplicate return vars")
