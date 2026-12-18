"""Turn a value for a blank into an RDF term of the blank's type (ADR-0018 D4).

A blank declares ``sh:class`` (it wants an IRI) or ``sh:datatype`` (it wants
a literal of exactly that datatype). :func:`blank_term` checks a value
against that declaration and returns the term; :func:`sparql_term` writes the
term as SPARQL text. Values are never pasted in as raw text.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from typing import Any

from rdflib import Literal, URIRef
from rdflib.namespace import RDF, XSD

from ontology_query_templates._sparql_text import is_iri
from ontology_query_templates.model import Parameter, TemplateError

_INTEGER_TYPES = frozenset(
    XSD[name]
    for name in (
        "integer",
        "int",
        "long",
        "short",
        "byte",
        "nonNegativeInteger",
        "nonPositiveInteger",
        "positiveInteger",
        "negativeInteger",
        "unsignedLong",
        "unsignedInt",
        "unsignedShort",
        "unsignedByte",
    )
)

_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\b": "\\b",
    "\f": "\\f",
}
# A backslash written as ``\\`` and followed by ``u0041`` would be read by a
# SPARQL parser as ``\`` + the codepoint escape ``\u0041`` (§19.2 expands
# those before anything else). Writing that backslash as two codepoint
# escapes survives the expansion as the ECHAR ``\\``.
_BACKSLASH_BEFORE_U = "\\u005C\\u005C"


def blank_term(template: str, param: Parameter, value: Any) -> URIRef | Literal:
    """Return the RDF term *value* stands for in blank *param* of *template*.

    Raises :class:`TemplateError` when the value is not of the blank's type:
    a class blank wants an absolute IRI; a datatype blank wants a literal of
    exactly the declared datatype (a string is read as that datatype's
    lexical form and must be well formed for it).
    """
    where = f"{template}.{param.name}"
    if param.class_iri is not None:
        return _iri_term(where, param.class_iri, value)
    if param.datatype is None:
        raise TemplateError(f"{where}: blank declares neither sh:class nor sh:datatype")
    return _literal_term(where, param.datatype, value)


def sparql_term(term: URIRef | Literal) -> str:
    """Write *term* as SPARQL text that parses back to the same term."""
    if isinstance(term, Literal):
        text = '"' + _escape(str(term)) + '"'
        if term.language:
            return f"{text}@{term.language}"
        if term.datatype is not None and term.datatype != XSD.string:
            if not is_iri(str(term.datatype)):
                raise TemplateError(f"datatype is not an absolute IRI: {str(term.datatype)!r}")
            return f"{text}^^<{term.datatype}>"
        return text
    if not is_iri(str(term)):
        raise TemplateError(f"not an absolute IRI: {str(term)!r}")
    return f"<{term}>"


def _iri_term(where: str, class_iri: URIRef, value: Any) -> URIRef:
    if isinstance(value, Literal) or not isinstance(value, str):
        raise TemplateError(
            f"{where} wants an IRI of class {class_iri}; got {type(value).__name__} {value!r}"
        )
    if not is_iri(value):
        raise TemplateError(f"{where} wants an IRI of class {class_iri}; {value!r} is not one")
    return URIRef(value)


def _literal_term(where: str, datatype: URIRef, value: Any) -> Literal:
    want = f"{where} wants a literal of {datatype}"
    if isinstance(value, Literal):
        got = value.datatype or (RDF.langString if value.language else XSD.string)
        if got != datatype:
            raise TemplateError(f"{want}; got a literal of {got}")
        if value.ill_typed:
            raise TemplateError(f"{want}; {str(value)!r} is not a valid {datatype}")
        return value
    if isinstance(value, URIRef):
        raise TemplateError(f"{want}; got the IRI {str(value)!r}")
    if datatype == RDF.langString:
        raise TemplateError(f"{want}; pass an rdflib Literal with a language tag")
    if isinstance(value, bool):
        if datatype != XSD.boolean:
            raise TemplateError(f"{want}; got a boolean")
        return Literal(value)
    if isinstance(value, str):
        if datatype == XSD.string:
            return Literal(value)
        return _checked(want, value, datatype)
    if isinstance(value, (int, float, Decimal)):
        return _number(want, value, datatype)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        lit = Literal(value)
        if lit.datatype != datatype:
            raise TemplateError(f"{want}; got a {type(value).__name__} ({lit.datatype})")
        return lit
    raise TemplateError(f"{want}; got {type(value).__name__} {value!r}")


def _number(want: str, value: int | float | Decimal, datatype: URIRef) -> Literal:
    if datatype == XSD.string:
        raise TemplateError(f"{want}; got the number {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        raise TemplateError(f"{want}; {value!r} is not a finite number")
    if isinstance(value, Decimal) and not value.is_finite():
        raise TemplateError(f"{want}; {value!r} is not a finite number")
    if datatype in _INTEGER_TYPES and not isinstance(value, int):
        raise TemplateError(f"{want}; {value!r} is not an integer")
    if isinstance(value, int):
        lexical = str(value)
    elif datatype == XSD.decimal:
        # xsd:decimal has no exponent form: write 1e+20 as 100000000000000000000.
        lexical = format(Decimal(repr(value)) if isinstance(value, float) else value, "f")
    elif isinstance(value, float):
        lexical = repr(value)
    else:
        lexical = str(value)
    return _checked(want, lexical, datatype)


def _checked(want: str, lexical: str, datatype: URIRef) -> Literal:
    lit = Literal(lexical, datatype=datatype)
    if lit.ill_typed:
        raise TemplateError(f"{want}; {lexical!r} is not a valid {datatype}")
    return lit


def _escape(lexical: str) -> str:
    out: list[str] = []
    for i, ch in enumerate(lexical):
        if ch == "\\" and lexical[i + 1 : i + 2] in {"u", "U"}:
            out.append(_BACKSLASH_BEFORE_U)
        else:
            out.append(_ESCAPES.get(ch, ch))
    return "".join(out)
