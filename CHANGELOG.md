# Changelog

## Unreleased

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
  to `False`. The automatic templates stay approved (ADR-0018 D6).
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
- `default_templates` raises `TemplateError` for a class or property IRI
  that SPARQL cannot carry, instead of pasting it into the query.
- LICENSE is the verbatim Apache License 2.0 text.

## 0.1.0 — 2026-12-15

Initial release for ADR-0018:

- Load `tq:QueryTemplate` nodes from an RDF graph.
- Static D4 checks (read-only, SHACL 2017 pre-binding bans, reserved blank names).
- Type-check and compile typed plans that chain templates into one SPARQL query.
- Automatic per-class templates (`byName`, object-property links, `details`).
- Compact model-facing descriptions.
