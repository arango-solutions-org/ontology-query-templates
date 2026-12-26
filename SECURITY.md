# Security policy

## Supported versions

This project is pre-1.0. Security fixes go to `main` and the next release;
older releases are not patched.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's
[private vulnerability report](https://github.com/arango-solutions-org/ontology-query-templates/security/advisories/new)
and include:

- what goes wrong, and what an attacker gains;
- the smallest template, plan, value or ontology that shows it;
- the version or commit you used.

## Scope

The library writes values and ontology IRIs into SPARQL text, so these are
security bugs:

- a value, IRI, datatype or prefix name that changes the structure of a
  compiled query;
- a template that passes `check_template` but compiles to an update, or to a
  query with `SERVICE`, `FROM` or another refused form;
- a blank left unfilled in a way that widens the query's results.

Not in scope: slow but valid queries, access control on the data source, and
bugs in rdflib or pyparsing, which should go to those projects.
