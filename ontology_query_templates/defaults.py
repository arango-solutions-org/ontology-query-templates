"""Automatic per-class templates (ADR-0018 D6)."""

from __future__ import annotations

from rdflib import OWL, RDF, RDFS, Graph, URIRef
from rdflib.namespace import XSD

from ontology_query_templates.model import (
    Parameter,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
)
from ontology_query_templates.namespace import TQ


def default_templates(
    ontology: Graph,
    *,
    namespace: URIRef | None = None,
    class_iris: tuple[URIRef, ...] | None = None,
) -> TemplateCatalog:
    """Build the automatic templates for each OWL/RDFS class in *ontology*.

    For each class ``C``:

    * **byName** — find instances whose ``rdfs:label`` or a ``*name*`` property
      matches a string blank;
    * **one per object property** — given a ``C``, list linked values;
    * **details** — project datatype properties of a given ``C``.

    Each is marked ``approved=True``: ADR-0018 D6 lets the automatic templates
    serve without a person's approval. Approval is not the safety check: the
    fabric still runs :func:`check_template` and its source checks (D4) on
    each before it serves.
    """
    ns: URIRef = namespace if namespace is not None else URIRef(str(TQ))
    classes = class_iris or tuple(_declared_classes(ontology))
    templates: list[QueryTemplate] = []
    for cls in classes:
        local = _local_name(cls)
        templates.append(_by_name(ns, cls, local))
        templates.append(_details(ontology, ns, cls, local))
        for prop, rng in _object_properties(ontology, cls):
            templates.append(_link(ns, cls, local, prop, rng))
    return TemplateCatalog(templates=tuple(templates))


def _declared_classes(ontology: Graph) -> list[URIRef]:
    found: set[URIRef] = set()
    for s in ontology.subjects(RDF.type, OWL.Class):
        if isinstance(s, URIRef):
            found.add(s)
    for s in ontology.subjects(RDF.type, RDFS.Class):
        if isinstance(s, URIRef):
            found.add(s)
    return sorted(found, key=str)


def _by_name(ns: URIRef, cls: URIRef, local: str) -> QueryTemplate:
    iri = URIRef(str(ns) + f"{_camel(local)}ByName")
    select = (
        "SELECT ?item WHERE {\n"
        f"  ?item a <{cls}> .\n"
        "  {\n"
        "    ?item <http://www.w3.org/2000/01/rdf-schema#label> $name\n"
        "  } UNION {\n"
        "    ?item ?nameProp $name .\n"
        '    FILTER(REGEX(STR(?nameProp), "name$", "i"))\n'
        "  }\n"
        "}"
    )
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=f"Find a {local} by name or label.",
        parameters=(
            Parameter(path=URIRef(str(ns) + "name"), name="name", datatype=XSD.string),
        ),
        returns=(ReturnColumn(var="item", class_iri=cls),),
        examples=(f"Find the {local} named …",),
        for_class=cls,
        approved=True,
    )


def _details(ontology: Graph, ns: URIRef, cls: URIRef, local: str) -> QueryTemplate:
    iri = URIRef(str(ns) + f"{_camel(local)}Details")
    props = list(_datatype_properties(ontology, cls))
    if not props:
        # ?item and $item would be one variable; check_template refuses that.
        select = (
            "SELECT ?instance WHERE {\n"
            f"  ?instance a <{cls}> .\n"
            "  FILTER(sameTerm(?instance, $item))\n"
            "}"
        )
        returns: tuple[ReturnColumn, ...] = (ReturnColumn(var="instance", class_iri=cls),)
    else:
        projections = " ".join(f"?{_local_name(p)}" for p, _ in props)
        triples = "\n".join(
            f"  OPTIONAL {{ $item <{p}> ?{_local_name(p)} }}" for p, _ in props
        )
        select = (
            f"SELECT {projections} WHERE {{\n"
            f"  $item a <{cls}> .\n"
            f"{triples}\n"
            "}"
        )
        returns = tuple(ReturnColumn(var=_local_name(p), datatype=dt) for p, dt in props)
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=f"Show details of a {local}.",
        parameters=(
            Parameter(path=URIRef(str(ns) + "item"), name="item", class_iri=cls),
        ),
        returns=returns,
        examples=(f"Show this {local}",),
        for_class=cls,
        approved=True,
    )


def _link(
    ns: URIRef, cls: URIRef, local: str, prop: URIRef, rng: URIRef | None
) -> QueryTemplate:
    prop_local = _local_name(prop)
    prop_camel = _camel(prop_local)
    link_name = f"{_camel(local)}{prop_camel[:1].upper()}{prop_camel[1:]}"
    iri = URIRef(str(ns) + link_name)
    select = f"SELECT ?related WHERE {{\n  $item <{prop}> ?related .\n}}"
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=f"List {prop_local} linked from a {local}.",
        parameters=(
            Parameter(path=URIRef(str(ns) + "item"), name="item", class_iri=cls),
        ),
        returns=(ReturnColumn(var="related", class_iri=rng),),
        examples=(f"What {prop_local} does this {local} have?",),
        for_class=cls,
        approved=True,
    )


def _object_properties(ontology: Graph, cls: URIRef) -> list[tuple[URIRef, URIRef | None]]:
    out: list[tuple[URIRef, URIRef | None]] = []
    for prop in ontology.subjects(RDFS.domain, cls):
        if not isinstance(prop, URIRef):
            continue
        rng_term = ontology.value(prop, RDFS.range)
        if isinstance(rng_term, URIRef) and str(rng_term).startswith(str(XSD)):
            continue
        is_object = (prop, RDF.type, OWL.ObjectProperty) in ontology
        is_data = (prop, RDF.type, OWL.DatatypeProperty) in ontology
        if is_data:
            continue
        if is_object or isinstance(rng_term, URIRef):
            rng = rng_term if isinstance(rng_term, URIRef) else None
            out.append((prop, rng))
    return out


def _datatype_properties(
    ontology: Graph, cls: URIRef
) -> list[tuple[URIRef, URIRef | None]]:
    out: list[tuple[URIRef, URIRef | None]] = []
    for prop in ontology.subjects(RDFS.domain, cls):
        if not isinstance(prop, URIRef):
            continue
        rng_term = ontology.value(prop, RDFS.range)
        if isinstance(rng_term, URIRef) and str(rng_term).startswith(str(XSD)):
            out.append((prop, rng_term))
        elif (prop, RDF.type, OWL.DatatypeProperty) in ontology:
            out.append((prop, rng_term if isinstance(rng_term, URIRef) else None))
    return out


def _local_name(iri: URIRef) -> str:
    text = str(iri)
    if "#" in text:
        return text.rsplit("#", 1)[-1]
    return text.rstrip("/").rsplit("/", 1)[-1]


def _camel(name: str) -> str:
    parts = [p for p in name.replace("-", "_").split("_") if p]
    if not parts:
        return "X"
    head = parts[0][:1].lower() + parts[0][1:]
    tail = "".join(p[:1].upper() + p[1:] for p in parts[1:])
    return head + tail
