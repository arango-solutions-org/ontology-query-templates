---
name: code-quality-review
description: Run the periodic repo-wide quality audit of ontology-query-templates — duplicate code, hardwired values, security (above all, text that reaches a compiled query unchecked), documentation drift from code, duplicated content across documents, and whether every documented rule has a check and a test — across the whole tree rather than one diff. Produces a ranked report plus a remediation plan grouped into PR-sized units. Use when asked for a code quality review, a codebase audit, a security review of the whole repo, a documentation audit, or a check for drift, duplication, hardcoded values or doc redundancy; and before a release. NOT for reviewing a single PR or diff — that is the built-in `/code-review`.
---

# Code Quality Review

The periodic whole-repo audit. `/code-review` looks at one change; this looks at the
codebase, in six dimensions, and is meant to be run every few weeks or before a release.

## Invocation

`/code-quality-review` — all six dimensions.
`/code-quality-review security` (or `duplication`, `hardwired`, `docs`,
`docs-duplication`, `rules`) — one.

The audit is read-only. Report first; change code only when asked to.

## The rule that makes it worth running

**Verify every finding against the source before reporting it, and say which ones you
executed.** A review that reports plausible findings is worse than no review: it costs a
maintainer the time it takes to discover the claim was inferred. Quote `file:line` you
have actually opened. Where a claim is reproducible, reproduce it and paste the output.
Where it is not, say what you read and what remains assumption.

This library is pure Python with no database and no model calls, so almost every claim
about it can be run: build the template or plan, call the function, show the result.

Lines marked **lead** are places to look, not findings. Check them like anything else.

## Method

1. Read `README.md` and the docstrings of `check_template`, `compile_plan` and
   `default_templates`. They say what is deliberate.
2. Read what is already known: the open issues, and the descriptions of recent pull
   requests, which list defects found and left alone. Report one of these as known, with
   its link, not as new.

   ```sh
   gh issue list
   gh pr list --state all --limit 20
   ```

3. Run what CI runs (`.github/workflows/ci.yml` is the authority), so the audit starts
   from a known state. In an environment with `pip install -e ".[dev]"`:

   ```sh
   ruff check .
   mypy
   pytest -q
   D=$(mktemp -d) && python -m build -o "$D" && python -m twine check "$D"/*
   ```

4. Read all of `ontology_query_templates/`. It is small enough to read in full, so do
   that rather than sampling. If you split the work between subagents, give each one the
   repo context below and verify its headline claims yourself.
5. Rank by consequence, distinguish deliberate design from drift, skip trivia, and state
   what came up clean.

Put scratch scripts outside the repository.

### 1. Duplicate code

Above all, **copies that have already drifted**: a guard present in one and missing in
its twin. **Leads:**

- the "local name of an IRI" rule: `_local_name` in `load.py` and in `defaults.py`, and
  `_short` in `describe.py`;
- `defaults.py`: the `QueryTemplate` construction repeated in `_by_name`, `_details`,
  `_link`, `_inverse_link` and `_key_links`, and the shared test for what counts as a
  datatype property in `_object_properties` and `_datatype_properties`;
- prefix and namespace checks in `validate.py` (`_check_prefix_agreement`) and `plan.py`
  (`_CompileContext.declare`);
- token walks written inline where `_sparql_text.py` has, or should have, a helper;
- parse-then-translate, with its error handling, in `validate.py` and `plan.py`.

`_sparql_text.py` is the seam for anything that reads SPARQL text. Some checks run twice
on purpose: `compile_plan` checks the finished query again for forbidden forms, and
`_check_blanks` compares the token layer with the parser. Do not propose removing either.

### 2. Hardwired values

Limits, namespaces, versions, reserved names. A named constant with its reason beside it
is fine. The sharpest findings are **a value and a copy of it that can disagree**:

- the version in `ontology_query_templates/__init__.py` against the tag in the README's
  install note and the top entry of `CHANGELOG.md`;
- the Python versions in `pyproject.toml` (`requires-python`, classifiers, ruff, mypy)
  against the matrix in `.github/workflows/ci.yml`;
- the vocabulary namespace in `namespace.py` against the README;
- `_MAX_DEPTH` in `plan.py`: whether a caller is told the limit anywhere;
- vocabulary IRIs written out where rdflib or `namespace.py` already names them.

The upper bounds on `hatchling`, `rdflib` and `pyparsing` are deliberate. The reason for
the first is beside it; check whether it still holds before proposing to lift it.

### 3. Security

The library turns values, templates and ontologies into query text that another system
runs. The person asking a question, or a model, controls plan values and plan shape. A
template or ontology may come from someone the caller does not fully trust. In order:

1. **Text that reaches a compiled query unchecked.** Trace every string that becomes
   SPARQL: values (`fill.py`), IRIs, datatypes and language tags, prefix names and
   namespaces, variable names, and the class and property IRIs in `defaults.py`. Each
   must pass through `sparql_term`, `is_iri`, `is_prefix_name` or `VARNAME_RE`, or be
   text `check_template` has parsed. Look for a path that skips them, including public
   functions called without `check_template` first.
2. **The token layer and the parser reading a query differently.** Filling edits tokens;
   rdflib decides what the text means. A comment, literal, escape or `<` that the two
   read differently can hide text from the checks. Try to build one.
3. **A form that should be refused and is not**: an update, `MINUS`, `SERVICE`, `VALUES`,
   `FROM`, or a blank used where the README says it cannot be.
4. **Input that hangs or crashes the caller**: regular expressions with nested
   repetition on long input, recursion whose depth the input controls, and exceptions
   other than `TemplateError` escaping a public function. Time it; do not guess.
5. **Approval.** Nothing loaded from RDF may come out `approved=True`.
6. **What `describe_templates` puts in a model prompt.** Descriptions and examples are
   written by a template's author. Check what the docstring promises, and say what a
   caller has to do about the rest.
7. **CI and packaging**: workflow permissions, action pinning, what the sdist and wheel
   contain.

Demand a concrete path: who the attacker is, what they control, what they get. Label
anything without one as hardening rather than a vulnerability.

**This repository is public. Never put an unfixed vulnerability in an issue, PR, commit
or file here.** Report it to the user only. `SECURITY.md` says what counts as a
security bug and gives the private route.

### 4. Documentation consistency

Docs against code: a documented name, argument, default, rule, path or guarantee the
source no longer matches. `README.md` matters most, because it is the package's long
description and its only manual. Then the docstrings, then the unreleased or latest part
of `CHANGELOG.md`. Released entries are history: do not rewrite them.

Check the guarantees as claims, not prose, by running them:

- "row for row" equality between `inline_flat=True` and the default, on data that has
  duplicates;
- each bullet in the README's list of what `check_template` refuses;
- the lists of XSD types whose lexical form is checked, and is not;
- the template names given as examples, such as `accountFromContractViaAccount`.

### 5. Duplicate content across documents

Docs repeating *each other*, which produces dimension-4 drift later. The unit is a
**fact**: a rule, a name, a list, a version. Every place it is written is a place it can
rot. It concentrates in the README, the docstrings of `check_template`, `compile_plan`
and `default_templates`, and the changelog.

Some overlap is deliberate, since a README reader and a `help()` reader are different
people. For each real finding, name which copy should be canonical and what the others
become: a link, a pointer, or a test that they agree.

### 6. Rules and their tests

There is no PRD here; the README is the public statement of the rules. Judge it as a
specification:

- **Traceability, both directions.** Every rule the README states is enforced in code and
  has a test that fails when the rule is removed. Every `raise TemplateError` a caller
  can reach is a rule stated somewhere a caller will read. List what is missing on
  either side.
- **Readability.** Can someone writing a first template find the rule that refused it,
  starting from the error message?
- **Bloat.** Rationale that has grown into the rule, history that belongs in the
  changelog, the same rule said twice in different words.
- **Self-contained.** The README, docstrings and error messages make sense to a reader
  who can open only this repository. A rule that is stated by citing a private document
  is a finding: state the rule itself.

## Prefer a test over a finding

A finding that can be checked mechanically should become an assertion that fails in CI,
rather than a paragraph someone has to rediscover. **Verify it fails without its fix**: a
guard nobody has watched fail is not yet a guard.

Already guarded, so do not propose again:

- the README's examples (`tests/test_readme.py`; read it to see which ones it covers);
- the wheel builds, passes `twine check`, installs and imports (`ci.yml`);
- strict typing of the package (`mypy`, configured in `pyproject.toml`).

Candidates as of 2026-12-26 — check that they are still missing before proposing:

- the README's install tag matches `__version__` and the top changelog entry;
- every name in `__all__` appears in the README or the package docstring;
- for random values that `blank_term` accepts, the term it returns survives `sparql_term`
  and the parser unchanged. Compare terms, not the caller's input: some values are
  normalised on the way in, such as the integer `007`, which becomes `7`.

## Repo context

- A small typed Python library: RDF in, SPARQL and descriptions out. `load.py` reads
  templates, `validate.py` checks them, `fill.py` turns values into terms, `plan.py`
  compiles plans, `defaults.py` builds the automatic templates, `describe.py` summarises
  them, `_sparql_text.py` is the token layer under all of it.
- "What this library does not do" in the README is the scope. A proposal to add one of
  those things is not an improvement.
- Other projects import its public names and pin an exact version or commit. Say when a
  fix changes the API, changes a generated template's name or text, or refuses a
  template that passed before; each needs a changelog entry.
- `mypy` covers the package, not `tests/`.
- Keep names of customers, hosts and private documents out of anything the review writes
  into the tree, a commit, an issue or a PR. If the tree already holds one, report it to
  the user privately.

## Known clean

Nothing recorded yet: no audit has been run with this skill. After a run, propose an
entry here with the date, the commit, and what was verified, so the next run can skip
what has not moved since (`git log <commit>.. -- <path>`). Record only what was checked,
and nothing about an unfixed vulnerability. Do not copy an entry from another
repository's version of this skill: it describes other code.

## Output

Two parts, and the second is the one that gets acted on.

### The report

Ranked by consequence, most severe first, leading with the single thing to fix today. Say
what is healthy before what is broken: it is context for how much the findings mean.

For each finding: `file:line`, the defect in one sentence, the scenario in which it
bites, the fix, and **whether you verified it by execution or it remains inference**.
Never blur those two.

### The plan

Group the findings into PR-sized units of one concern each: small enough to review in
five minutes, reversible, and passing CI alone. Then:

- **Order them**, and say why: which must land first, and which are independent.
- **For each unit, say whether it becomes a test or stays a prose finding.**
- **Separate the mechanical from the judgment calls**, because the second kind needs a
  decision from someone.
- **Say what you are deliberately not proposing**, and why.

Give both in your reply. Do not commit the report. Then offer to open the units as
separate PRs, holding back anything the security section says to keep private.
