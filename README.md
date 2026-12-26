# ontology-query-templates

Checked, typed, composable SPARQL query templates kept with an ontology. A
question is answered from a template (or a typed plan that chains them) before
a model writes SPARQL from scratch.

This is the engine decided in ADR-0018 of the Contextual Data Fabric, a
private repository; the rules this library enforces are described below. It
has no database and makes no model calls — only RDF in, SPARQL and
descriptions out — so the fabric, AOE and arango-sparql-py can share it.

```bash
pip install "ontology-query-templates @ git+https://github.com/arango-solutions-org/ontology-query-templates.git"
```

The package is not on PyPI yet. To pin a version, add its tag after `.git`, such as `@v0.2.0`.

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

## Writing a template

```turtle
@prefix c:    <https://example.org/onto#> .
@prefix tq:   <https://arango.ai/ns/ontology-query-templates#> .
@prefix sh:   <http://www.w3.org/ns/shacl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix owl:  <http://www.w3.org/2002/07/owl#> .

# The prefixes the SPARQL uses. Turtle @prefix lines do not reach the query.
<https://example.org/onto>
    a owl:Ontology ;
    sh:declare [ sh:prefix "c" ; sh:namespace "https://example.org/onto#"^^xsd:anyURI ] .

c:Account tq:template tq:accountByName .

tq:accountByName
    a tq:QueryTemplate ;
    sh:description "Find an account by name." ;
    sh:prefixes <https://example.org/onto> ;
    sh:parameter [ sh:path tq:name ; sh:datatype xsd:string ] ;
    tq:returns [ tq:var "account" ; sh:class c:Account ] ;
    skos:example "Which account is named Northwind?" ;
    sh:select """
      SELECT ?account WHERE {
        ?account a c:Account ; c:name $name .
      }
    """ .
```

**Prefixes.** A prefix the query uses must be declared, either with
`sh:prefixes` (SHACL §5.2.1: `sh:prefixes/owl:imports*/sh:declare`) or with a
`PREFIX` line at the top of `sh:select`; otherwise write full IRIs. Turtle's
own `@prefix` lines do not count, and neither do the prefixes rdflib binds by
default (`xsd:` included). Use `QueryTemplate.sparql`, not `.select`, to run
or parse a template: it puts the `sh:prefixes` declarations in front.

**`check_template` refuses a template when:**

- `sh:select` does not parse as SPARQL, is an update, or is not a `SELECT`;
- it uses `MINUS`, `SERVICE`, `VALUES` or `FROM` (in any template, with
  blanks or without), `BASE`, a `\u` codepoint escape, or an undeclared prefix;
- a comment ends at a carriage return with no line feed after it (parsers
  disagree on where such a comment ends);
- a `sh:prefixes` name is not a SPARQL prefix name, or a blank's `sh:class`
  or `sh:datatype` is not an absolute IRI;
- a declared blank does not appear as `$name` (matched as a whole name, so
  `$acctId` does not count for a blank `acct`), or a `$name` is not a declared
  blank;
- a blank is also written `?name`, is projected, is renamed with `AS`, or is
  used inside a sub-query (SHACL 2017 Appendix A asks a sub-query to return
  every blank, which a value written into the query cannot be);
- a blank declares both `sh:class` and `sh:datatype`, neither, or a name that
  is not a SPARQL variable name; or a `tq:returns` column is not projected;
- a blank stands alone as a `GROUP BY` or `ORDER BY` condition, where SPARQL
  does not take a value (`ORDER BY DESC($v)` and `HAVING(COUNT(?x) > $v)` are
  fine), or is listed in `tq:returns` (`SELECT *` returns it only until it is
  filled).

**Values for blanks.** A `sh:class` blank takes an absolute IRI. A
`sh:datatype` blank takes a literal of exactly that datatype: an rdflib
`Literal` must carry it; a string is read as that datatype's lexical form and
must be well formed (a string for an `xsd:string` blank stays a string, even
one that starts with `http`); a number, boolean or date must fit. For the XSD
numeric, boolean, date, time, duration and binary types, a string must match
the XSD 1.1 lexical form, and a `double` or `float` must be finite. Anything
else raises `TemplateError`. The form of a value for any other datatype
(`xsd:anyURI`, `xsd:language`, a custom one) is not checked. Every value is
written into the query as an RDF term, escaped, so a brace, quote, backslash
or newline in a value cannot change the query.

**Approval.** Templates read from RDF load with `approved=False`. ADR-0018 D6
lets only the automatic templates (`default_templates`) serve without a
person's approval; the vocabulary has no term yet that records one for a
loaded template. Approval is not the safety check: every template, automatic
or not, must pass `check_template` and the fabric's source checks.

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

`compile_plan` checks every template it uses, keeps the outer template's query
whole, and joins each inner template as a sub-query that returns only its
`output` column under a fresh variable name. The compiled query is parsed
before it is returned.

A system that cannot run a sub-query everywhere — a federation that runs one
only where the whole query reads one source — can pass `inline_flat=True`.
An inner template whose query is flat then joins the outer group directly:
its projection is plain variables (no `DISTINCT`, `REDUCED`, expression or
`*`), its WHERE group holds only triple patterns and `FILTER`s (no nested
group, no `BIND`), and nothing follows the group (no `GROUP BY`, `HAVING`,
`ORDER BY`, `LIMIT` or `OFFSET`). Each of its variables is renamed fresh and
its `output` column takes the name that fills the outer blank, so the answers
are the sub-query's, row for row. An inner template that is not flat, or one
nested in an outer template that projects `*`, stays a sub-query.

Build the automatic per-class templates and describe them for a model prompt:

```python
from ontology_query_templates import KeyLink, default_templates, describe_templates

catalog = default_templates(ontology, key_links=links)
print(describe_templates(catalog))
```

For each class the automatic templates are:

- **a search by name** on each of the class's own datatype properties whose
  name ends in `name` (`accountByName` for `c:accountName`; `contactByFullName`
  and `contactByNickname` when a class has two). The query names the
  property, so a source that maps no `rdfs:label` and takes no variable
  predicate can still answer it. A class with no such property gets none;
- **its details**: its datatype properties, for a given instance;
- **each object property, both ways**: what a given instance links to, and,
  when the property's range is a class, which instances link to a given one
  (`accountFromContractViaAccount`).

`key_links` adds links the ontology does not hold as object properties: a
`KeyLink(from_class, from_property, to_class, to_property)` says a
`from_class`'s `from_property` holds the value a `to_class`'s `to_property`
holds, such as an `accountId` on a usage record and on an account. Each gives
two templates, one each way (`usageToAccountViaAccountId`,
`accountFromUsageViaAccountId`). The caller declares them; the library reads
no database.

A class or property whose IRI SPARQL cannot write (one with a space, say) is
skipped, with its links; the rest of the ontology still gets templates. Each
skip is logged as a warning and listed in `catalog.skipped`.

## What this library does not do

- Fill blanks as ArangoDB bind parameters — that is arango-sparql-py.
- Translate or test-run templates on a live source — arango-sparql-py (AQL) and
  the fabric (Ontop).
- Choose a template for an English question or amend FR-19 — the fabric.
- Author or version templates in a UI — AOE, after the trial.
