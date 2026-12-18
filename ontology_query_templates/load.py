"""Read ``tq:QueryTemplate`` nodes from an RDF graph."""

from __future__ import annotations

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, SH
from rdflib.term import Identifier, Node

from ontology_query_templates.model import (
    Parameter,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
    TemplateError,
)
from ontology_query_templates.namespace import QUERY_TEMPLATE, RETURNS, TEMPLATE, VAR

SKOS_EXAMPLE = URIRef("http://www.w3.org/2004/02/skos/core#example")


def load_templates(graph: Graph) -> TemplateCatalog:
    """Load every ``tq:QueryTemplate`` in *graph* into a catalog.

    Prefixes a template declares with ``sh:prefixes`` are read as SHACL
    §5.2.1 defines them (``sh:prefixes/owl:imports*/sh:declare``, each a
    ``sh:prefix`` and ``sh:namespace``) and kept on
    :attr:`QueryTemplate.prefixes`.

    Every loaded template is **unapproved** (``approved=False``): ADR-0018 D6
    lets only the automatic templates serve without a person's approval, and
    the template vocabulary has no term yet that records one.

    Does not run safety checks; call :func:`check_template` (or the fabric's
    source checks) before serving a template.
    """
    class_of: dict[URIRef, URIRef] = {}
    for cls, tmpl in graph.subject_objects(TEMPLATE):
        if isinstance(cls, URIRef) and isinstance(tmpl, URIRef):
            class_of[tmpl] = cls

    templates: list[QueryTemplate] = []
    for iri in graph.subjects(RDF.type, QUERY_TEMPLATE):
        if not isinstance(iri, URIRef):
            continue
        templates.append(_load_one(graph, iri, class_of.get(iri)))
    return TemplateCatalog(templates=tuple(templates))


def _load_one(graph: Graph, iri: URIRef, for_class: URIRef | None) -> QueryTemplate:
    select = _required_literal(graph, iri, SH.select)
    description = _one_literal(graph, iri, SH.description) or ""
    examples = tuple(
        str(o) for o in graph.objects(iri, SKOS_EXAMPLE) if isinstance(o, Literal)
    )
    parameters = tuple(
        _load_parameter(graph, node)
        for node in graph.objects(iri, SH.parameter)
        if isinstance(node, Node)
    )
    returns = tuple(
        _load_return(graph, node)
        for node in graph.objects(iri, RETURNS)
        if isinstance(node, Node)
    )
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=description,
        parameters=parameters,
        returns=returns,
        examples=examples,
        for_class=for_class,
        approved=False,
        prefixes=_load_prefixes(graph, iri),
    )


def _load_prefixes(graph: Graph, iri: URIRef) -> tuple[tuple[str, str], ...]:
    """Prefix declarations along ``sh:prefixes/owl:imports*/sh:declare``."""
    found: dict[str, str] = {}
    pending: list[Node] = list(graph.objects(iri, SH.prefixes))
    visited: set[Node] = set()
    while pending:
        holder = pending.pop()
        if holder in visited:
            continue
        visited.add(holder)
        pending.extend(graph.objects(holder, OWL.imports))
        for decl in graph.objects(holder, SH.declare):
            prefix_term = graph.value(decl, SH.prefix)
            namespace_term = graph.value(decl, SH.namespace)
            if not isinstance(prefix_term, Literal) or namespace_term is None:
                raise TemplateError(
                    f"{iri}: sh:declare needs a literal sh:prefix and an sh:namespace: {decl}"
                )
            prefix = str(prefix_term)
            namespace = str(namespace_term)
            if prefix in found and found[prefix] != namespace:
                # SHACL §5.2.1: such a shapes graph is ill-formed.
                raise TemplateError(
                    f"{iri}: prefix '{prefix}' is declared as both <{found[prefix]}> "
                    f"and <{namespace}>"
                )
            found[prefix] = namespace
    return tuple(sorted(found.items()))


def _load_parameter(graph: Graph, node: Node) -> Parameter:
    path = graph.value(node, SH.path)
    if not isinstance(path, URIRef):
        raise TemplateError(f"sh:parameter missing sh:path URI: {node}")
    class_iri = graph.value(node, SH["class"])
    datatype = graph.value(node, SH.datatype)
    optional_term = graph.value(node, SH.optional)
    optional = bool(
        optional_term is not None and str(optional_term).lower() in {"true", "1"}
    )
    if class_iri is not None and not isinstance(class_iri, URIRef):
        raise TemplateError(f"sh:class must be a URI: {class_iri}")
    if datatype is not None and not isinstance(datatype, URIRef):
        raise TemplateError(f"sh:datatype must be a URI: {datatype}")
    return Parameter(
        path=path,
        name=_local_name(path),
        class_iri=class_iri if isinstance(class_iri, URIRef) else None,
        datatype=datatype if isinstance(datatype, URIRef) else None,
        optional=optional,
    )


def _load_return(graph: Graph, node: Node) -> ReturnColumn:
    var_term = graph.value(node, VAR)
    if var_term is None:
        raise TemplateError(f"tq:returns missing tq:var: {node}")
    var = str(var_term).lstrip("?")
    class_iri = graph.value(node, SH["class"])
    datatype = graph.value(node, SH.datatype)
    return ReturnColumn(
        var=var,
        class_iri=class_iri if isinstance(class_iri, URIRef) else None,
        datatype=datatype if isinstance(datatype, URIRef) else None,
    )


def _required_literal(graph: Graph, subject: Identifier, predicate: URIRef) -> str:
    value = _one_literal(graph, subject, predicate)
    if value is None:
        raise TemplateError(f"{subject} missing {predicate}")
    return value


def _one_literal(graph: Graph, subject: Identifier, predicate: URIRef) -> str | None:
    value = graph.value(subject, predicate)
    if value is None:
        return None
    if not isinstance(value, Literal):
        raise TemplateError(f"{predicate} on {subject} must be a literal")
    return str(value)


def _local_name(iri: URIRef) -> str:
    text = str(iri)
    if "#" in text:
        return text.rsplit("#", 1)[-1]
    return text.rstrip("/").rsplit("/", 1)[-1]
