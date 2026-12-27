"""In-memory shapes for templates and plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rdflib import URIRef


class TemplateError(ValueError):
    """A template or plan that fails a check this library owns."""


@dataclass(frozen=True, slots=True)
class Parameter:
    """One typed blank (`sh:parameter`).

    The SPARQL placeholder is ``$`` plus the local name of :attr:`path`
    (SHACL path → ``$account`` for ``tq:account``).
    """

    path: URIRef
    name: str
    class_iri: URIRef | None = None
    datatype: URIRef | None = None
    optional: bool = False


@dataclass(frozen=True, slots=True)
class ReturnColumn:
    """One typed column a template returns (`tq:returns` / `tq:var`)."""

    var: str
    class_iri: URIRef | None = None
    datatype: URIRef | None = None


@dataclass(frozen=True, slots=True)
class QueryTemplate:
    """One checked, read-only SPARQL ``SELECT`` with typed blanks."""

    iri: URIRef
    local_name: str
    select: str
    description: str = ""
    parameters: tuple[Parameter, ...] = ()
    returns: tuple[ReturnColumn, ...] = ()
    examples: tuple[str, ...] = ()
    for_class: URIRef | None = None
    #: Set only by a person's approval, or by :func:`default_templates` for
    #: the automatic templates, which need none. Templates read from RDF load unapproved.
    approved: bool = False
    #: ``(prefix, namespace)`` pairs from ``sh:prefixes`` (SHACL §5.2.1).
    prefixes: tuple[tuple[str, str], ...] = ()

    @property
    def sparql(self) -> str:
        """The complete query: ``sh:prefixes`` declarations, then ``sh:select``.

        Use this, not :attr:`select`, to run or parse a template that declares
        its prefixes with ``sh:prefixes``; the two are equal when it does not.
        """
        if not self.prefixes:
            return self.select
        block = "".join(f"PREFIX {p}: <{ns}>\n" for p, ns in self.prefixes)
        return block + self.select


@dataclass(slots=True)
class TemplateCatalog:
    """Templates indexed for lookup by IRI and by local name.

    ``skipped`` says, one line each, what :func:`default_templates` left out
    because its IRI cannot be written in SPARQL.
    """

    templates: tuple[QueryTemplate, ...] = ()
    _by_iri: dict[URIRef, QueryTemplate] = field(default_factory=dict, repr=False)
    _by_name: dict[str, QueryTemplate] = field(default_factory=dict, repr=False)
    skipped: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        by_iri: dict[URIRef, QueryTemplate] = {}
        by_name: dict[str, QueryTemplate] = {}
        for tmpl in self.templates:
            if tmpl.iri in by_iri:
                raise TemplateError(f"duplicate template IRI: {tmpl.iri}")
            if tmpl.local_name in by_name:
                raise TemplateError(f"duplicate template name: {tmpl.local_name}")
            by_iri[tmpl.iri] = tmpl
            by_name[tmpl.local_name] = tmpl
        self._by_iri = by_iri
        self._by_name = by_name

    def get(self, name_or_iri: str | URIRef) -> QueryTemplate:
        if isinstance(name_or_iri, URIRef):
            try:
                return self._by_iri[name_or_iri]
            except KeyError as exc:
                raise TemplateError(f"unknown template: {name_or_iri}") from exc
        if name_or_iri in self._by_name:
            return self._by_name[name_or_iri]
        as_iri = URIRef(name_or_iri)
        if as_iri in self._by_iri:
            return self._by_iri[as_iri]
        raise TemplateError(f"unknown template: {name_or_iri}")

    def for_class(self, class_iri: URIRef) -> tuple[QueryTemplate, ...]:
        return tuple(t for t in self.templates if t.for_class == class_iri)


@dataclass(frozen=True, slots=True)
class KeyLink:
    """A link declared as a shared key, not as an object property: a
    ``from_class`` whose ``from_property`` holds the value a ``to_class``'s
    ``to_property`` holds (an ``accountId`` on a usage record and on an
    account). :func:`~ontology_query_templates.default_templates` makes a
    template each way from one. The caller declares these; the library reads
    no database."""

    from_class: URIRef
    from_property: URIRef
    to_class: URIRef
    to_property: URIRef


@dataclass(frozen=True, slots=True)
class PlanNode:
    """One step in a typed plan: use a template, or a literal input value.

    Nested nodes fill blanks. A leaf is either a literal (``value`` set) or a
    template use whose outputs feed the parent through ``output``.
    """

    use: str | None = None
    inputs: dict[str, PlanNode | Any] = field(default_factory=dict)
    output: str | None = None
    value: Any = None

    @property
    def is_literal(self) -> bool:
        return self.use is None and self.value is not None


@dataclass(frozen=True, slots=True)
class Plan:
    """A typed plan the model writes; the engine type-checks and compiles it."""

    root: PlanNode

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        """Read a plan from plain data, such as parsed JSON.

        A step is ``{"use": ..., "inputs": {...}, "output": ...}`` and a value
        is ``{"value": ...}`` or the bare value. Any other key in either is an
        error, so a misspelled one is reported and not ignored.

        An input may be named ``name`` or ``$name``, and an output ``item`` or
        ``?item``: :func:`~ontology_query_templates.describe_templates` lists
        them with the sign, and a model copies what it reads.
        """
        try:
            return cls(root=_node_from_dict(data))
        except RecursionError as exc:
            raise TemplateError("plan is nested too deeply") from exc


def _refuse_unknown_keys(data: dict[Any, Any], known: set[str]) -> None:
    unknown = sorted(repr(key) for key in data if key not in known)
    if unknown:
        raise TemplateError(
            f"unknown key in plan node: {', '.join(unknown)}; expected {', '.join(sorted(known))}"
        )


def _bare(name: Any, sign: str) -> Any:
    """*name* without the *sign* a template's listing writes before it."""
    return name[1:] if isinstance(name, str) and name.startswith(sign) else name


def _node_from_dict(data: Any) -> PlanNode:
    if not isinstance(data, dict):
        return PlanNode(value=data)
    if "use" not in data and "value" in data:
        _refuse_unknown_keys(data, {"value"})
        return PlanNode(value=data["value"])
    if "use" not in data:
        # bare literal wrapped only if caller passed a non-plan mapping
        raise TemplateError(f"plan node needs 'use' or a literal value: {data!r}")
    _refuse_unknown_keys(data, {"use", "inputs", "output"})
    raw_inputs = data.get("inputs")
    if raw_inputs is None:
        raw_inputs = {}
    if not isinstance(raw_inputs, dict):
        raise TemplateError("plan 'inputs' must be an object")
    inputs: dict[str, PlanNode | Any] = {}
    for written, child in raw_inputs.items():
        key = _bare(written, "$")
        if key in inputs:
            raise TemplateError(f"plan input '{key}' is given twice, with and without '$'")
        if isinstance(child, dict) and ("use" in child or "value" in child):
            inputs[key] = _node_from_dict(child)
        else:
            inputs[key] = PlanNode(value=child)
    return PlanNode(
        use=str(data["use"]),
        inputs=inputs,
        output=_bare(data.get("output"), "?"),
    )
