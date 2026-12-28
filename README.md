# ontology-query-templates

[![CI](https://github.com/arango-solutions-org/ontology-query-templates/actions/workflows/ci.yml/badge.svg)](https://github.com/arango-solutions-org/ontology-query-templates/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/arango-solutions-org/ontology-query-templates/blob/main/LICENSE)

Checked, typed, composable SPARQL query templates kept with an ontology.

A language model that writes SPARQL from scratch can get it wrong in ways that
are hard to spot. With this library, a model (or any other caller) picks a
template that has already been checked, or chains several in a small typed
plan, and supplies only the values. The library:

- loads templates written in RDF, next to the ontology they query;
- checks each one: it must be a read-only `SELECT` whose blanks can be filled
  safely;
- builds a set of templates automatically from an ontology's classes and
  properties;
- describes the templates compactly for a model prompt;
- compiles a plan and its values into one SPARQL query.

It connects to no database and makes no model calls: RDF goes in, SPARQL and
descriptions come out. Run the SPARQL on any engine you like.

The project is in alpha: the API and the checks can change between 0.x
releases. The [changelog](https://github.com/arango-solutions-org/ontology-query-templates/blob/main/CHANGELOG.md)
lists what changed.

## Install

Python 3.11 or later.

```bash
pip install ontology-query-templates
```

To try unreleased changes, install from `main`:

```bash
pip install "ontology-query-templates @ git+https://github.com/arango-solutions-org/ontology-query-templates.git"
```

## Vocabulary (`tq:`)

Three terms SHACL does not supply live under
`https://arango.ai/ns/ontology-query-templates#` (prefix `tq`). The namespace
is an identifier; there is no page at that address.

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

c:Account tq:template tq:accountByName , tq:accountContracts .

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

tq:accountContracts
    a tq:QueryTemplate ;
    sh:description "Given an account, list its contracts." ;
    sh:prefixes <https://example.org/onto> ;
    sh:parameter [ sh:path tq:account ; sh:class c:Account ] ;
    tq:returns [ tq:var "contract" ; sh:class c:Contract ] ;
    skos:example "What contracts does Northwind have?" ;
    sh:select """
      SELECT ?contract WHERE {
        ?contract a c:Contract ; c:account $account .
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
- a blank has a name SHACL reserves: `this`, `shapesGraph`, `currentShape`,
  `path`, `PATH`, `value`, `message` or `failure`;
- a blank stands alone as a `GROUP BY` or `ORDER BY` condition, where SPARQL
  does not take a value (`ORDER BY DESC($v)` and `HAVING(COUNT(?x) > $v)` are
  fine), or is listed in `tq:returns` (`SELECT *` returns it only until it is
  filled);
- a blank stands anywhere else its value cannot be written: a `sh:datatype`
  blank as a predicate or a `GRAPH` name, where SPARQL takes no literal.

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

Pass a date that has a timezone (`2024-01-01+05:00`) as a string. rdflib drops
the timezone when it builds a `Literal`, unless you give it `normalize=False`.

**Optional blanks.** A blank with `sh:optional true` may be left out of a
plan; it is then an ordinary, unbound variable. `BOUND($name)` is true when
the blank is filled, so `FILTER(!BOUND($status) || ?s = $status)` filters by
status only when one is given. Without the `BOUND` test, `FILTER(?s = $status)`
matches nothing when the blank is left out.

**Approval.** `QueryTemplate.approved` records whether a template may be used
without a person reviewing it first. Automatic templates (`default_templates`)
have `approved=True`. Templates read from RDF load with `approved=False`,
because the vocabulary has no term yet that records an approval. The library
does not act on the flag: your application decides what to do with an
unapproved template. Approval is not the safety check: every template,
automatic or not, must pass `check_template`.

## Use

Load templates, check them, compile a plan. With the example above saved as
`templates.ttl`, this finds the account named Northwind and lists its
contracts:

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
`output` column under a fresh variable name. A row in which the inner template
has no value for that column is dropped, so a missing value matches nothing.
The compiled query is parsed before it is returned.

A plan may name an input `name` or `$name`, and an output `account` or
`?account`: `describe_templates` lists them with the sign, so a model that
copies the listing writes a plan that is accepted.

A plan can nest templates three levels deep, and a template cannot be used
inside itself. The inner template's `output` column must have the class or
datatype the blank declares. With `ontology=`, a column of a subclass fits too
(by `rdfs:subClassOf`); without it, only the same class does.

An outer template that takes an inner one must list its columns: with
`SELECT *` the variable that joins the two would be a column of the result, so
`compile_plan` refuses it.

The inner template's value is known in the outer template's own WHERE group,
not in a group nested inside it. Another template can therefore fill a blank
only if every nested group (`OPTIONAL`, `UNION`, braces) that reads it in a
`FILTER` or `BIND` also has it in a triple pattern of its own; a `FILTER`
directly in an `OPTIONAL` of the outer group is fine as it is. An `OPTIONAL`
inside a nested group cannot match on such a blank either. `compile_plan`
refuses a plan that breaks this. A value given in the plan itself works
anywhere.

A system that cannot run a sub-query everywhere — a federation that runs one
only where the whole query reads one source — can pass `inline_flat=True`.
An inner template whose query is flat then joins the outer group directly:
its projection is plain variables (no `DISTINCT`, `REDUCED`, expression or
`*`), its WHERE group holds only triple patterns and `FILTER`s (no nested
group, no `BIND`), and nothing follows the group (no `GROUP BY`, `HAVING`,
`ORDER BY`, `LIMIT` or `OFFSET`). Each of its variables is renamed fresh and
its `output` column takes the name that fills the outer blank, so the answers
are the sub-query's, row for row. An inner template that is not flat, one
whose `output` column can be empty, or one nested in an outer template that
counts `DISTINCT *`, stays a sub-query.

Build the automatic per-class templates and describe them for a model prompt:

```python
from rdflib import Graph, Namespace
from ontology_query_templates import KeyLink, default_templates, describe_templates

C = Namespace("https://example.org/onto#")
ontology = Graph().parse("ontology.ttl", format="turtle")
links = [KeyLink(C.Usage, C.accountId, C.Account, C.accountId)]  # optional; see below

catalog = default_templates(ontology, key_links=links)
print(describe_templates(catalog))
```

The description of a template includes its author's own text: the description
and the example questions. Review templates from a source you do not trust
before you put that text in a prompt.

For each class the automatic templates are:

- **a search by name** on each of the class's own datatype properties whose
  name ends in `name` (`accountByName` for `c:accountName`; `contactByFullName`
  and `contactByNickname` when a class has two). The query names the
  property, so a source that maps no `rdfs:label` and takes no variable
  predicate can still answer it. A property whose range is `rdf:langString`
  is matched on its text, whatever the language tag. A class with no such
  property gets none;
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

- Run queries, or test a template against a live source. `check_template` sees
  only the SPARQL and the blanks, so check separately that your source can
  answer a template.
- Translate SPARQL to another query language. For ArangoDB, see
  [arango-sparql-py](https://github.com/arango-solutions-org/arango-sparql-py),
  which translates SPARQL to AQL.
- Choose a template for a question. `describe_templates` gives a model what it
  needs to choose; calling the model is up to you.
- Provide a UI for writing or versioning templates.

## Development

```bash
git clone https://github.com/arango-solutions-org/ontology-query-templates.git
cd ontology-query-templates
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

ruff check .
mypy
pytest
```

CI runs the same checks on Python 3.11, 3.12 and 3.13.

## Contributing

Report bugs and ask questions in
[issues](https://github.com/arango-solutions-org/ontology-query-templates/issues).
Pull requests are welcome; contributors outside Arango must first sign a
contributor license agreement, as the
[contributing guide](https://github.com/arango-solutions-org/.github/blob/main/CONTRIBUTING.md)
explains. Report security problems privately, as the
[security policy](https://github.com/arango-solutions-org/ontology-query-templates/blob/main/SECURITY.md)
describes.

## License

[Apache License 2.0](https://github.com/arango-solutions-org/ontology-query-templates/blob/main/LICENSE)
