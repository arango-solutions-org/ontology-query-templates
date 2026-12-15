# Changelog

## 0.1.0 — 2026-12-15

Initial release for ADR-0018:

- Load `tq:QueryTemplate` nodes from an RDF graph.
- Static D4 checks (read-only, SHACL 2017 pre-binding bans, reserved blank names).
- Type-check and compile typed plans that chain templates into one SPARQL query.
- Automatic per-class templates (`byName`, object-property links, `details`).
- Compact model-facing descriptions.
