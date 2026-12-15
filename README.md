# ontology-query-templates

Checked, typed, composable SPARQL query templates kept with an ontology. A
question is answered from a template (or a typed plan that chains them) before
a model writes SPARQL from scratch.

This is the engine decided in
[ADR-0018](https://github.com/arango-solutions-org/contextual-data-fabric/blob/main/docs/architecture/module-05-federated-query-engine/adr/ADR-0018-ontology-query-templates.md)
of the Contextual Data Fabric. It has no database and makes no model calls —
only RDF in, SPARQL and descriptions out — so the fabric, AOE and
arango-sparql-py can share it.

```bash
pip install ontology-query-templates
```

## Vocabulary (`tq:`)

Three terms SHACL does not supply live under
`https://arango.ai/ns/ontology-query-templates#` (prefix `tq`):

| Term | Role |
| --- | --- |
| `tq:QueryTemplate` | the type of a template |
| `tq:template` | link from a class to its templates |
| `tq:returns` / `tq:var` | typed result columns |

Blanks use SHACL `sh:parameter` (`sh:path`, `sh:class` / `sh:datatype`); the
query is `sh:select`; examples are `skos:example`. The blank named by
`sh:path tq:account` is filled as `$account`.

## Use

Load templates, check them, compile a plan:

```python
from rdflib import Graph
from ontology_query_templates import (
    Plan,
    check_template,
    compile_plan,
    load_templates,
)

g = Graph().parse("templates.ttl", format="turtle")
catalog = load_templates(g)
for tmpl in catalog.templates:
    check_template(tmpl)

plan = Plan.from_dict({
    "use": "accountContracts",
    "inputs": {
        "account": {
            "use": "accountByName",
            "inputs": {"name": "Northwind"},
            "output": "account",
        }
    },
})
compiled = compile_plan(plan, catalog, ontology=g)
print(compiled.sparql)
```

Build the automatic per-class templates and describe them for a model prompt:

```python
from ontology_query_templates import default_templates, describe_templates

catalog = default_templates(ontology)
print(describe_templates(catalog))
```

## What this library does not do

- Fill blanks as ArangoDB bind parameters — that is arango-sparql-py.
- Translate or test-run templates on a live source — arango-sparql-py (AQL) and
  the fabric (Ontop).
- Choose a template for an English question or amend FR-19 — the fabric.
- Author or version templates in a UI — AOE, after the trial.

Tracked as [contextual-data-fabric#558](https://github.com/arango-solutions-org/contextual-data-fabric/issues/558).
