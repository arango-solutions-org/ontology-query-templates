"""Turn a value for a blank into an RDF term of the blank's type.

A blank declares ``sh:class`` (it wants an IRI) or ``sh:datatype`` (it wants
a literal of exactly that datatype). :func:`blank_term` checks a value
against that declaration and returns the term; :func:`sparql_term` writes the
term as SPARQL text. Values are never pasted in as raw text.
"""

from __future__ import annotations

import datetime as dt
import math
import re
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

_INTEGER_LEX = r"[+-]?[0-9]+"
_DECIMAL_LEX = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
_FLOAT_LEX = rf"{_DECIMAL_LEX}(?:[Ee][+-]?[0-9]+)?|[+-]?INF|NaN"
_YEAR = r"-?(?:[1-9][0-9]{3,}|0[0-9]{3})"
_MONTH = r"(?:0[1-9]|1[0-2])"
_DAY = r"(?:0[1-9]|[12][0-9]|3[01])"
_YEAR_MONTH_DAY = f"{_YEAR}-{_MONTH}-{_DAY}"
_MONTH_DAY = (
    r"(?:(?:0[13578]|1[02])-(?:0[1-9]|[12][0-9]|3[01])"
    r"|(?:0[469]|11)-(?:0[1-9]|[12][0-9]|30)"
    r"|02-(?:0[1-9]|[12][0-9]))"
)
_TIME_OF_DAY = r"(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?|24:00:00(?:\.0+)?)"
_REQUIRED_TIMEZONE = r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))"
_TIMEZONE = f"{_REQUIRED_TIMEZONE}?"
# The lookaheads require at least one field after "P", and after "T".
_DURATION_START = r"-?P(?=[0-9T])"
_DURATION_YEAR_MONTH = r"(?:[0-9]+Y)?(?:[0-9]+M)?"
_DURATION_DAY_TIME = (
    r"(?:[0-9]+D)?(?:T(?=[0-9])(?:[0-9]+H)?(?:[0-9]+M)?(?:[0-9]+(?:\.[0-9]+)?S)?)?"
)
_B64 = r"[A-Za-z0-9+/]\s*"
_BASE64 = (
    rf"(?:(?:{_B64}){{4}})*"
    rf"(?:(?:{_B64}){{2}}[AEIMQUYcgkosw048]\s*=|{_B64}[AQgw]\s*=\s*=)?"
)

#: XSD 1.1 lexical spaces for the datatypes whose values rdflib reads with a
#: lenient Python parser (``int("1_000")``, ``Decimal("NaN")``, an ISO date
#: for a dateTime, ``"***"`` as empty base64) or does not check at all
#: (``gYear``). A string for one of these must match before rdflib reads it.
_LEXICAL = {
    **{t: re.compile(_INTEGER_LEX) for t in _INTEGER_TYPES},
    XSD.decimal: re.compile(_DECIMAL_LEX),
    XSD.double: re.compile(_FLOAT_LEX),
    XSD.float: re.compile(_FLOAT_LEX),
    XSD.boolean: re.compile(r"true|false|1|0"),
    XSD.date: re.compile(_YEAR_MONTH_DAY + _TIMEZONE),
    XSD.dateTime: re.compile(f"{_YEAR_MONTH_DAY}T{_TIME_OF_DAY}{_TIMEZONE}"),
    XSD.time: re.compile(_TIME_OF_DAY + _TIMEZONE),
    XSD.dateTimeStamp: re.compile(f"{_YEAR_MONTH_DAY}T{_TIME_OF_DAY}{_REQUIRED_TIMEZONE}"),
    XSD.gYear: re.compile(_YEAR + _TIMEZONE),
    XSD.gYearMonth: re.compile(f"{_YEAR}-{_MONTH}{_TIMEZONE}"),
    XSD.gMonth: re.compile(f"--{_MONTH}{_TIMEZONE}"),
    XSD.gMonthDay: re.compile(f"--{_MONTH_DAY}{_TIMEZONE}"),
    XSD.gDay: re.compile(f"---{_DAY}{_TIMEZONE}"),
    XSD.duration: re.compile(_DURATION_START + _DURATION_YEAR_MONTH + _DURATION_DAY_TIME),
    XSD.yearMonthDuration: re.compile(_DURATION_START + _DURATION_YEAR_MONTH),
    XSD.dayTimeDuration: re.compile(_DURATION_START + _DURATION_DAY_TIME),
    XSD.base64Binary: re.compile(_BASE64),
}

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
            f"{where} wants an IRI of class {class_iri}; got {type(value).__name__} {_shown(value)}"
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
        if value.ill_typed or not _lexical_ok(str(value), datatype):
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
    raise TemplateError(f"{want}; got {type(value).__name__} {_shown(value)}")


def _number(want: str, value: int | float | Decimal, datatype: URIRef) -> Literal:
    if datatype == XSD.string:
        raise TemplateError(f"{want}; got the number {_shown(value)}")
    if isinstance(value, float) and not math.isfinite(value):
        raise TemplateError(f"{want}; {value!r} is not a finite number")
    if isinstance(value, Decimal) and not value.is_finite():
        raise TemplateError(f"{want}; {value!r} is not a finite number")
    if datatype in _INTEGER_TYPES and not isinstance(value, int):
        raise TemplateError(f"{want}; {value!r} is not an integer")
    if isinstance(value, int):
        try:
            lexical = str(value)
        except ValueError as exc:  # Python limits how many digits it converts
            raise TemplateError(f"{want}; the integer has too many digits") from exc
    elif datatype == XSD.decimal:
        # xsd:decimal has no exponent form: write 1e+20 as 100000000000000000000.
        lexical = format(Decimal(repr(value)) if isinstance(value, float) else value, "f")
    elif isinstance(value, float):
        lexical = repr(value)
    else:
        lexical = str(value)
    return _checked(want, lexical, datatype)


def _shown(value: Any) -> str:
    try:
        return repr(value)
    except ValueError:  # an integer with more digits than Python converts
        return "with too many digits to show"


def _checked(want: str, lexical: str, datatype: URIRef) -> Literal:
    if not _lexical_ok(lexical, datatype):
        raise TemplateError(f"{want}; {lexical!r} is not a valid {datatype}")
    lit = Literal(
        lexical.strip() if datatype in _LEXICAL else lexical,
        datatype=datatype,
        # rdflib rewrites a value it reads. Python dates have no timezone, so
        # "2024-01-01+05:00" would become "2024-01-01", a different value.
        normalize=datatype != XSD.date,
    )
    if lit.ill_typed:
        raise TemplateError(f"{want}; {lexical!r} is not a valid {datatype}")
    if isinstance(lit.value, float) and not math.isfinite(lit.value):
        # rdflib writes these as "nan" / "inf", outside the XSD lexical space;
        # a Python float NaN or infinity is refused the same way.
        raise TemplateError(f"{want}; {lexical!r} is not a finite number")
    return lit


def _lexical_ok(lexical: str, datatype: URIRef) -> bool:
    """False if *lexical* is outside the XSD lexical space of *datatype*.

    Datatypes without an entry in ``_LEXICAL`` are left to rdflib's own
    check, and one rdflib does not know (a custom datatype) is accepted as it
    is: it is still written as an escaped literal. Leading and trailing
    whitespace is allowed (XSD ``collapse``).
    """
    pattern = _LEXICAL.get(datatype)
    return pattern is None or pattern.fullmatch(lexical.strip(" \t\n\r")) is not None


def _escape(lexical: str) -> str:
    out: list[str] = []
    for i, ch in enumerate(lexical):
        if ch == "\\" and lexical[i + 1 : i + 2] in {"u", "U"}:
            out.append(_BACKSLASH_BEFORE_U)
        else:
            out.append(_ESCAPES.get(ch, ch))
    return "".join(out)
