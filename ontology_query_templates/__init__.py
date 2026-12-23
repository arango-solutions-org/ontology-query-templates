"""Checked, typed SPARQL query templates kept with an ontology.

Entry points:

* :func:`load_templates` reads ``tq:QueryTemplate`` nodes from an RDF graph.
* :func:`check_template` applies the SHACL 2017 pre-binding and read-only rules.
* :func:`typecheck_plan` / :func:`compile_plan` check and compile a typed plan
  that chains templates (ADR-0018 D3).
* :func:`default_templates` builds the automatic per-class templates (D6).
* :func:`describe_templates` summarises templates for a model prompt (D5).

The vocabulary lives under :data:`TQ` (prefix ``tq``). The fabric, AOE and
arango-sparql-py call this library; it never talks to a database or a model.
"""

from __future__ import annotations

from ontology_query_templates.defaults import default_templates
from ontology_query_templates.describe import describe_templates
from ontology_query_templates.load import load_templates
from ontology_query_templates.model import (
    KeyLink,
    Parameter,
    Plan,
    PlanNode,
    QueryTemplate,
    ReturnColumn,
    TemplateCatalog,
    TemplateError,
)
from ontology_query_templates.namespace import TQ
from ontology_query_templates.plan import compile_plan, typecheck_plan
from ontology_query_templates.validate import check_template

__version__ = "0.1.0"

__all__ = [
    "TQ",
    "KeyLink",
    "Parameter",
    "Plan",
    "PlanNode",
    "QueryTemplate",
    "ReturnColumn",
    "TemplateCatalog",
    "TemplateError",
    "__version__",
    "check_template",
    "compile_plan",
    "default_templates",
    "describe_templates",
    "load_templates",
    "typecheck_plan",
]
