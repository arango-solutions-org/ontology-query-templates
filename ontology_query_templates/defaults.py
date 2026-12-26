"""Automatic per-class templates."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Iterable
from dataclasses import replace

from rdflib import OWL, RDF, RDFS, Graph, URIRef
from rdflib.namespace import XSD

from ontology_query_templates._sparql_text import is_iri
from ontology_query_templates.fill import sparql_term
from ontology_query_templates.model import (
    KeyLink,
    Parameter,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
)
from ontology_query_templates.namespace import TQ

logger = logging.getLogger(__name__)


def default_templates(
    ontology: Graph,
    *,
    namespace: URIRef | None = None,
    class_iris: tuple[URIRef, ...] | None = None,
    key_links: Iterable[KeyLink] = (),
) -> TemplateCatalog:
    """Build the automatic templates for each OWL/RDFS class in *ontology*.

    For each class ``C``:

    * **by name** — for each of ``C``'s own datatype properties whose local
      name ends in ``name`` (``name``, ``accountName``, ``fullName``), find the
      ``C`` whose value equals a string blank. The template is ``cByName``
      when ``C`` has one such property and ``cBy<Property>`` for each when it
      has several; a class with none gets no search by name. The query names
      the property: there is no variable predicate and no ``rdfs:label``,
      which a source that maps neither cannot answer. A property whose range
      is ``rdf:langString`` is compared by its text, in any language;
    * **one per object property, each way** — given a ``C``, list what it
      links to (``cProp``); and, for an object property whose range is a
      class ``D``, given a ``D``, list the ``C`` that link to it
      (``dFromCVia<Prop>``);
    * **details** — project datatype properties of a given ``C``.

    *key_links* adds templates for links declared as a shared key rather
    than as an object property: a ``from_class`` whose ``from_property``
    holds the same value as a ``to_class``'s ``to_property``. Each gives two
    templates, one each way: given a ``from_class``, list the ``to_class``
    it refers to (``fromToToVia<FromProperty>``), and given a ``to_class``,
    list the ``from_class`` that refer to it (``toFromFromVia<FromProperty>``).
    The library reads no database: the caller passes the links it declares.

    Each is marked ``approved=True``: an automatic template needs no person's
    approval. Approval is not the safety check: run :func:`check_template` on
    each, and any checks your data source needs, before serving it.

    Class and property IRIs are written into the queries as SPARQL IRIs. One
    that cannot be (a space, ``>``, ``{`` and the like, which Turtle's
    ``\\u`` escapes allow) never becomes query text: that class or property is
    skipped, with any link to or from it, and the rest of the ontology still
    gets its templates. Each skip is logged as a warning and listed in the
    catalog's ``skipped``. A key link the caller passes with such an IRI that
    the ontology does not hold raises :class:`TemplateError`.

    Two classes (or two properties of one class) with the same local name
    would make the same template name; each of those names gets a short,
    stable suffix taken from the IRIs it was made from.
    """
    ns: URIRef = namespace if namespace is not None else URIRef(str(TQ))
    classes = tuple(dict.fromkeys(class_iris or _declared_classes(ontology)))
    made: list[tuple[QueryTemplate, str]] = []
    unwritable: set[URIRef] = set()
    skipped: list[str] = []

    def writable(what: str, *iris: URIRef | None) -> bool:
        bad = [iri for iri in iris if iri is not None and not is_iri(str(iri))]
        if bad:
            unwritable.update(bad)
            shown = ", ".join(repr(str(iri)) for iri in bad)
            skipped.append(f"{what}: not an absolute IRI SPARQL can write: {shown}")
        return not bad

    wanted: set[URIRef] = set()
    for cls in classes:
        if not writable("class", cls):
            continue
        wanted.add(cls)
        local = _local_name(cls)
        data = [
            (prop, dt)
            for prop, dt in _datatype_properties(ontology, cls)
            if writable(f"property of {cls}", prop)
        ]
        names = _name_properties(data)
        ranges = dict(data)
        for prop in names:
            tmpl = _by_name(ns, cls, local, prop, ranges[prop], only=len(names) == 1)
            made.append((tmpl, f"{cls} {prop}"))
        made.append((_details(ns, cls, local, data), str(cls)))
        for prop, rng in _object_properties(ontology, cls):
            if not writable(f"link from {cls}", prop, rng):
                continue
            made.append((_link(ns, cls, local, prop, rng), f"{cls} {prop}"))
            if rng is not None:
                made.append((_inverse_link(ns, cls, local, prop, rng), f"{rng} {prop} {cls}"))
    for link in dict.fromkeys(key_links):
        ends = (link.from_class, link.from_property, link.to_class, link.to_property)
        if unwritable.intersection(ends):
            writable("key link", *ends)
        elif link.from_class in wanted or link.to_class in wanted:
            made.extend(_key_links(ns, link))
    for line in skipped:
        logger.warning("automatic templates skip a %s", line)
    return TemplateCatalog(templates=_unique_names(ns, made), skipped=tuple(skipped))


def _unique_names(ns: URIRef, made: list[tuple[QueryTemplate, str]]) -> tuple[QueryTemplate, ...]:
    counts: dict[str, int] = {}
    for tmpl, _source in made:
        counts[tmpl.local_name] = counts.get(tmpl.local_name, 0) + 1
    out: list[QueryTemplate] = []
    for tmpl, source in made:
        if counts[tmpl.local_name] == 1:
            out.append(tmpl)
            continue
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:8]
        name = f"{tmpl.local_name}_{digest}"
        out.append(replace(tmpl, iri=URIRef(str(ns) + name), local_name=name))
    return tuple(out)


def _declared_classes(ontology: Graph) -> list[URIRef]:
    found: set[URIRef] = set()
    for s in ontology.subjects(RDF.type, OWL.Class):
        if isinstance(s, URIRef):
            found.add(s)
    for s in ontology.subjects(RDF.type, RDFS.Class):
        if isinstance(s, URIRef):
            found.add(s)
    return sorted(found, key=str)


def _name_properties(props: list[tuple[URIRef, URIRef | None]]) -> list[URIRef]:
    """Those of a class's datatype properties whose local name ends in
    ``name``, in IRI order."""
    return sorted((prop for prop, _ in props if _NAME.search(_local_name(prop))), key=str)


_NAME = re.compile(r"name$", re.IGNORECASE)


def _by_name(
    ns: URIRef, cls: URIRef, local: str, prop: URIRef, rng: URIRef | None, *, only: bool
) -> QueryTemplate:
    prop_local = _local_name(prop)
    suffix = "Name" if only else _cap(_camel(prop_local))
    iri = URIRef(str(ns) + f"{_camel(local)}By{suffix}")
    # "Ann" and "Ann"@en are different terms: compare the text of a tagged name.
    tagged = rng == RDF.langString
    value = "?value .\n  FILTER(STR(?value) = $name)" if tagged else "$name ."
    select = (
        "SELECT ?item WHERE {\n"
        f"  ?item a {sparql_term(cls)} ;\n"
        f"        {sparql_term(prop)} {value}\n"
        "}"
    )
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=f"Find a {local} whose {prop_local} is the given text.",
        parameters=(Parameter(path=URIRef(str(ns) + "name"), name="name", datatype=XSD.string),),
        returns=(ReturnColumn(var="item", class_iri=cls),),
        examples=(f"Find the {local} whose {prop_local} is …",),
        for_class=cls,
        approved=True,
    )


def _details(
    ns: URIRef, cls: URIRef, local: str, props: list[tuple[URIRef, URIRef | None]]
) -> QueryTemplate:
    iri = URIRef(str(ns) + f"{_camel(local)}Details")
    if not props:
        # ?item and $item would be one variable; check_template refuses that.
        select = (
            "SELECT ?instance WHERE {\n"
            f"  ?instance a {sparql_term(cls)} .\n"
            "  FILTER(sameTerm(?instance, $item))\n"
            "}"
        )
        returns: tuple[ReturnColumn, ...] = (ReturnColumn(var="instance", class_iri=cls),)
    else:
        names = _var_names([_local_name(p) for p, _ in props], taken={"item"})
        projections = " ".join(f"?{n}" for n in names)
        triples = "\n".join(
            f"  OPTIONAL {{ $item {sparql_term(p)} ?{n} }}"
            for (p, _), n in zip(props, names, strict=True)
        )
        select = f"SELECT {projections} WHERE {{\n  $item a {sparql_term(cls)} .\n{triples}\n}}"
        returns = tuple(
            ReturnColumn(var=n, datatype=dt) for (_, dt), n in zip(props, names, strict=True)
        )
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=f"Show details of a {local}.",
        parameters=(Parameter(path=URIRef(str(ns) + "item"), name="item", class_iri=cls),),
        returns=returns,
        examples=(f"Show this {local}",),
        for_class=cls,
        approved=True,
    )


def _link(ns: URIRef, cls: URIRef, local: str, prop: URIRef, rng: URIRef | None) -> QueryTemplate:
    prop_local = _local_name(prop)
    prop_camel = _camel(prop_local)
    link_name = f"{_camel(local)}{prop_camel[:1].upper()}{prop_camel[1:]}"
    iri = URIRef(str(ns) + link_name)
    select = f"SELECT ?related WHERE {{\n  $item {sparql_term(prop)} ?related .\n}}"
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=f"List {prop_local} linked from a {local}.",
        parameters=(Parameter(path=URIRef(str(ns) + "item"), name="item", class_iri=cls),),
        returns=(ReturnColumn(var="related", class_iri=rng),),
        examples=(f"What {prop_local} does this {local} have?",),
        for_class=cls,
        approved=True,
    )


def _inverse_link(ns: URIRef, cls: URIRef, local: str, prop: URIRef, rng: URIRef) -> QueryTemplate:
    """Given a ``rng``, list the ``cls`` whose ``prop`` points at it."""
    prop_local = _local_name(prop)
    rng_local = _local_name(rng)
    name = f"{_camel(rng_local)}From{_cap(_camel(local))}Via{_cap(_camel(prop_local))}"
    iri = URIRef(str(ns) + name)
    select = f"SELECT ?related WHERE {{\n  ?related {sparql_term(prop)} $item .\n}}"
    return QueryTemplate(
        iri=iri,
        local_name=_local_name(iri),
        select=select,
        description=f"List the {local} whose {prop_local} is a given {rng_local}.",
        parameters=(Parameter(path=URIRef(str(ns) + "item"), name="item", class_iri=rng),),
        returns=(ReturnColumn(var="related", class_iri=cls),),
        examples=(f"Which {local} records point at this {rng_local} by {prop_local}?",),
        for_class=rng,
        approved=True,
    )


def _key_links(ns: URIRef, link: KeyLink) -> list[tuple[QueryTemplate, str]]:
    """The two templates a shared-key link gives, one each way."""
    from_local = _local_name(link.from_class)
    to_local = _local_name(link.to_class)
    via = _cap(_camel(_local_name(link.from_property)))
    keys = f"{_local_name(link.from_property)} = {_local_name(link.to_property)}"
    source = f"{link.from_class} {link.from_property} {link.to_class} {link.to_property}"
    forward = (
        f"{_camel(from_local)}To{_cap(_camel(to_local))}Via{via}",
        f"  $item {sparql_term(link.from_property)} ?key .\n"
        f"  ?related a {sparql_term(link.to_class)} ;\n"
        f"           {sparql_term(link.to_property)} ?key .\n",
        link.from_class,
        link.to_class,
        f"List the {to_local} a given {from_local} refers to ({keys}).",
        f"Which {to_local} does this {from_local} belong to?",
    )
    backward = (
        f"{_camel(to_local)}From{_cap(_camel(from_local))}Via{via}",
        f"  $item {sparql_term(link.to_property)} ?key .\n"
        f"  ?related a {sparql_term(link.from_class)} ;\n"
        f"           {sparql_term(link.from_property)} ?key .\n",
        link.to_class,
        link.from_class,
        f"List the {from_local} that refer to a given {to_local} ({keys}).",
        f"Which {from_local} records does this {to_local} have?",
    )
    out: list[tuple[QueryTemplate, str]] = []
    for name, body, given, returned, description, example in (forward, backward):
        iri = URIRef(str(ns) + name)
        # The blank's class is written into the query too: $item must be one.
        select = f"SELECT ?related WHERE {{\n  $item a {sparql_term(given)} .\n{body}}}"
        out.append(
            (
                QueryTemplate(
                    iri=iri,
                    local_name=_local_name(iri),
                    select=select,
                    description=description,
                    parameters=(
                        Parameter(path=URIRef(str(ns) + "item"), name="item", class_iri=given),
                    ),
                    returns=(ReturnColumn(var="related", class_iri=returned),),
                    examples=(example,),
                    for_class=given,
                    approved=True,
                ),
                f"{source} {name}",
            )
        )
    return out


#: Ranges outside the XSD namespace whose values are still literals.
_LITERAL_RANGES = frozenset(
    {RDFS.Literal, RDF.langString, RDF.HTML, RDF.XMLLiteral, RDF.PlainLiteral}
)


def _is_literal_range(rng: object) -> bool:
    return isinstance(rng, URIRef) and (rng in _LITERAL_RANGES or str(rng).startswith(str(XSD)))


def _object_properties(ontology: Graph, cls: URIRef) -> list[tuple[URIRef, URIRef | None]]:
    out: list[tuple[URIRef, URIRef | None]] = []
    for prop in ontology.subjects(RDFS.domain, cls):
        if not isinstance(prop, URIRef):
            continue
        rng_term = ontology.value(prop, RDFS.range)
        if _is_literal_range(rng_term):
            continue
        is_object = (prop, RDF.type, OWL.ObjectProperty) in ontology
        is_data = (prop, RDF.type, OWL.DatatypeProperty) in ontology
        if is_data:
            continue
        if is_object or isinstance(rng_term, URIRef):
            rng = rng_term if isinstance(rng_term, URIRef) else None
            out.append((prop, rng))
    return out


def _datatype_properties(ontology: Graph, cls: URIRef) -> list[tuple[URIRef, URIRef | None]]:
    out: list[tuple[URIRef, URIRef | None]] = []
    for prop in ontology.subjects(RDFS.domain, cls):
        if not isinstance(prop, URIRef):
            continue
        rng_term = ontology.value(prop, RDFS.range)
        if _is_literal_range(rng_term):
            out.append((prop, URIRef(str(rng_term))))
        elif (prop, RDF.type, OWL.DatatypeProperty) in ontology:
            out.append((prop, rng_term if isinstance(rng_term, URIRef) else None))
    return out


def _local_name(iri: URIRef) -> str:
    text = str(iri)
    if "#" in text:
        return text.rsplit("#", 1)[-1]
    return text.rstrip("/").rsplit("/", 1)[-1]


def _var_names(locals_: list[str], *, taken: set[str]) -> list[str]:
    """SPARQL variable names for property local names, distinct and not in *taken*.

    ``start-date`` becomes ``start_date``: SPARQL variable names allow only
    letters, digits and ``_`` (here kept to ASCII).
    """
    used = set(taken)
    out: list[str] = []
    for local in locals_:
        base = re.sub(r"[^A-Za-z0-9_]", "_", local) or "value"
        name = base
        n = 1
        while name in used:
            n += 1
            name = f"{base}_{n}"
        used.add(name)
        out.append(name)
    return out


def _cap(name: str) -> str:
    return name[:1].upper() + name[1:]


def _camel(name: str) -> str:
    parts = [p for p in name.replace("-", "_").split("_") if p]
    if not parts:
        return "X"
    head = parts[0][:1].lower() + parts[0][1:]
    tail = "".join(p[:1].upper() + p[1:] for p in parts[1:])
    return head + tail
