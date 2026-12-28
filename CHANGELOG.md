# Changelog

## 0.2.6 — 2026-12-28

- A string for an `xsd:date` blank keeps its timezone. `2024-01-01+05:00` was
  written into the query as `2024-01-01`, with no error, so the query could
  match the wrong rows. An rdflib `Literal` loses the timezone before this
  library sees it, unless it is built with `normalize=False`.

## 0.2.5 — 2026-12-27

- Two prefixes may name one namespace, in one template or across the templates
  of a plan. `check_template` or `compile_plan` used to fail with "Unknown
  namespace prefix". The compiled query uses the first prefix for both.
- `check_template` accepts the empty prefix (`PREFIX : <...>`, `:name`). It
  used to refuse it with "prefix 'prefix:' is not declared".
- `Plan.from_dict` accepts an input named `$name` and an output named `?item`,
  as `describe_templates` lists them. A model that copied the sign had its plan
  refused with "unknown input '$name'". An input given both ways is refused.

## 0.2.4 — 2026-12-27

Security fix:

- `compile_plan` and `typecheck_plan` refuse to fill a blank from another
  template when the value would not reach every use of the blank: a `FILTER`
  or `BIND` inside a nested group whose own patterns do not bind it, or an
  `OPTIONAL` inside a nested group that matches on it. There the blank was a
  free variable, so the query could lose rows or, under `NOT EXISTS`,
  `OPTIONAL` or `COALESCE`, return rows the filter should have removed. A
  value given in the plan itself was not affected. The README says where a
  chained blank may be used.

Other changes. Some templates and plans that passed before are now refused.

- `check_template` writes a value into each blank and parses the result. It
  now refuses a `sh:datatype` blank used as a predicate or a `GRAPH` name,
  which passed the check and then failed in `compile_plan`.
- A plan that fills a blank of a `SELECT *` template from another template is
  refused. The result had an extra column, such as `oqt1_account`. List the
  template's columns instead; a value given in the plan still works.
- Two templates in a plan that both use a blank-node label, such as `_:b`, no
  longer share it. With `inline_flat=True` the two became one node, and rows
  were lost; without it, the query was one that SPARQL does not allow.
- A template that calls itself by its full IRI is refused, as it is by name.
- `describe_templates` puts a description or example that has line breaks on
  one line. A line break could make one template look like two. Its docstring
  no longer says the text holds no sample data: examples are their author's.
- The README states the limits on a plan (three levels, no template inside
  itself, `ontology=` for subclasses) and the blank names SHACL reserves.

## 0.2.3 — 2026-12-26

First release on PyPI: `pip install ontology-query-templates`.

Two security fixes:

- `compile_plan` drops a row in which an inner template has no value for its
  `output` column. Such a row left the outer blank a free variable, so the
  outer query matched every value instead of none. The automatic `...Details`
  templates, whose columns are all optional, were affected. The compiled
  sub-query gains a `FILTER(BOUND(...))` where the value may be missing, and
  `inline_flat=True` keeps that inner template as a sub-query.
- A backslash escape in a prefixed name, such as `c:cost\$v`, is read as part
  of the name. The `$v` was filled as if it were a blank, which could let a
  value change the query.

Other changes:

- `BOUND($name)` works on a filled blank: it is true. A template with
  `FILTER(!BOUND($name) || ?x = $name)`, the usual way to use an optional
  blank, passed `check_template` but did not compile once the blank was given
  a value. When an inner template filled the blank and its column was empty,
  the filter let every row through; it now lets none through.
- `Plan.from_dict` refuses a key it does not know, such as `input` for
  `inputs`; it used to ignore it. `inputs` must be an object or null.
- Three inputs that raised another exception now raise `TemplateError`: a
  template or a plan nested too deeply to read, and an integer with more digits
  than Python converts to text.
- `load_templates` refuses a template with two values where one is meant
  (`sh:select`, or a blank's or column's `sh:path`, `sh:class`, `sh:datatype`,
  `sh:optional` or `tq:var`). It used to pick one.
- `load_templates` refuses a `tq:returns` column whose `sh:class` or
  `sh:datatype` is not an IRI, as it does for a blank. It used to drop the type.

Changes to the automatic templates (`default_templates`).

- A property whose range is `rdfs:Literal`, `rdf:langString`, `rdf:HTML`,
  `rdf:XMLLiteral` or `rdf:PlainLiteral` holds a value even when the ontology
  does not call it an `owl:DatatypeProperty`. It used to give link templates to
  a class named `Literal`; it now appears in the class's details, and gives a
  search by name when its name ends in `name`.
- The search by name on an `rdf:langString` property compares the text of the
  name, so it finds `"Ann"@en`. It used to find nothing.
- A class or a key link passed twice counts once, instead of raising.

## 0.2.2 — 2026-12-26

- Pushing a version tag publishes that version to PyPI. This version was not
  published there; the library behaves as it does in 0.2.1.

## 0.2.1 — 2026-12-26

- The README and docstrings explain the library without reference to private
  repositories, and the README's examples run as written.
- Added a security policy.

## 0.2.0 — 2026-12-26

Checks that let a template through and then failed, or lost a column, later
(#1). Some templates that passed `check_template` before are now refused.

- `check_template` refuses a blank that is itself a `GROUP BY` or `ORDER BY`
  condition; the filled query did not parse.
- `check_template` refuses a `tq:returns` column that is a blank. Under
  `SELECT *` it passed, and the column was gone once the blank was filled.
- `check_template` refuses `FROM` and `FROM NAMED`.
- A string for an XSD `gYear`, `gYearMonth`, `gMonth`, `gMonthDay`, `gDay`,
  `dateTimeStamp`, `duration`, `yearMonthDuration`, `dayTimeDuration` or
  `base64Binary` blank must match the XSD lexical form. The README says which
  datatypes stay unchecked.
- `default_templates` skips a class or property whose IRI SPARQL cannot write,
  with its links, instead of raising for the whole ontology. Each skip is
  logged as a warning and listed in the new `TemplateCatalog.skipped`. A key
  link passed with such an IRI that the ontology does not hold still raises.
- The README installs from git, since the package is not on PyPI, and no
  longer links to a private repository.

Nested plans without a sub-query.

- `compile_plan(..., inline_flat=True)` joins a flat inner template into the
  outer query's group instead of as a sub-query, with its variables renamed
  fresh; the answers are the same row for row. The default is unchanged. A
  system that runs a sub-query only on one source, as some federated query
  planners do, can run a nested plan this way. See the README for what counts
  as flat.

Automatic templates a federation can plan, and links declared as shared keys.

- The search by name now names the class's own `*name` datatype property
  (`?item a C ; c:accountName $name`) instead of matching `rdfs:label` or any
  property whose IRI ends in `name` through a variable predicate. A source
  that maps no `rdfs:label`, or refuses a variable predicate, can answer it.
  A class with several such properties gets one template each
  (`contactByFullName`); one with none gets no search by name, where it used
  to get one that matched only labels.
- Each object property whose range is a class also gives the inverse
  template: given a `D`, list the `C` that link to it
  (`dFromCVia<Property>`).
- `default_templates(..., key_links=...)` takes `KeyLink` declarations, links
  held as a shared key value rather than an object property, and makes a
  template each way from each.

Fixes from the review in #1. Some templates that passed `check_template`
before are now refused; see the README for the full list of checks.

- Filling a blank no longer edits the query as plain text: a brace, quote,
  backslash or newline in a value cannot change the query, and the compiled
  query is parsed before it is returned.
- A value must have the blank's type: an IRI for a `sh:class` blank, a
  literal of exactly the declared datatype for a `sh:datatype` blank. A string
  for an `xsd:string` blank stays a literal even when it starts with `http`.
  An invalid IRI raises `TemplateError`.
- Blanks are matched as whole variable names; a `$name` left unfilled is an
  error, and an unfilled optional blank becomes an ordinary variable.
- `check_template` parses the query, refuses updates by parsing (no more
  false positives on `?with` or a literal "Copy"), refuses `MINUS`, `SERVICE`
  and `VALUES` in every template, refuses undeclared prefixes, and checks that
  every `tq:returns` column is projected.
- `sh:prefixes` (with `sh:declare` and `owl:imports`) is read into
  `QueryTemplate.prefixes`; `QueryTemplate.sparql` is the query with those
  declarations in front.
- An inner template in a plan returns only its `output` column, under a fresh
  name, so its other columns cannot join the outer query by accident. The
  outer template's projection, `DISTINCT`, `ORDER BY` and `LIMIT` are kept.
- Templates loaded from RDF are unapproved; `QueryTemplate.approved` defaults
  to `False`. The automatic templates stay approved.
- Default templates: a property such as `start-date` becomes the variable
  `?start_date`; classes or properties that share a local name get distinct
  template names instead of an error.
- `check_template` refuses a comment ended by a bare carriage return, a
  `sh:prefixes` name that is not a SPARQL prefix name, and a blank whose
  `sh:class` or `sh:datatype` is not an absolute IRI; each of these could put
  text the check never saw into a compiled query. `compile_plan` also checks
  the compiled query for `MINUS`, `SERVICE` and `VALUES`.
- A string for an XSD numeric, boolean, date, dateTime or time blank must
  match the XSD lexical form; `double` and `float` values must be finite.
- `default_templates` no longer pastes a class or property IRI that SPARQL
  cannot carry into the query.
- LICENSE is the verbatim Apache License 2.0 text.

## 0.1.0 — 2026-12-15

Initial release:

- Load `tq:QueryTemplate` nodes from an RDF graph.
- Static checks (read-only, SHACL 2017 pre-binding bans, reserved blank names).
- Type-check and compile typed plans that chain templates into one SPARQL query.
- Automatic per-class templates (`byName`, object-property links, `details`).
- Compact model-facing descriptions.
