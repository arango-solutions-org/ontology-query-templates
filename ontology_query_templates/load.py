"""Read ``tq:QueryTemplate`` nodes from an RDF graph."""

from __future__ import annotations

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, SH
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
    )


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
