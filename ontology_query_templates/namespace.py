"""The ``tq:`` terms, for what SHACL does not supply."""

from __future__ import annotations

from rdflib import Namespace

#: IRI namespace for ontology query templates. Preferred prefix: ``tq``.
TQ = Namespace("https://arango.ai/ns/ontology-query-templates#")

QUERY_TEMPLATE = TQ.QueryTemplate
TEMPLATE = TQ.template
RETURNS = TQ.returns
VAR = TQ.var
