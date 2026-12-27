"""The ``tq:`` terms, for what SHACL does not supply."""

from __future__ import annotations

from rdflib import Namespace, URIRef

#: IRI namespace for ontology query templates. Preferred prefix: ``tq``.
TQ = Namespace("https://arango.ai/ns/ontology-query-templates#")

QUERY_TEMPLATE = TQ.QueryTemplate
TEMPLATE = TQ.template
RETURNS = TQ.returns
VAR = TQ.var


def local_name(iri: URIRef) -> str:
    """The last part of *iri*: after ``#``, or else after the last ``/``."""
    text = str(iri)
    if "#" in text:
        return text.rsplit("#", 1)[-1]
    return text.rstrip("/").rsplit("/", 1)[-1]
