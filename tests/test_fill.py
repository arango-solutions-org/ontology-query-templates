"""Values for blanks are checked against the blank's type (issue #1, item 3)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import RDF, XSD
from rdflib.plugins.sparql import prepareQuery

from ontology_query_templates.fill import blank_term, is_iri, sparql_term
from ontology_query_templates.model import Parameter, TemplateError

ACCOUNT = URIRef("https://example.org/onto#Account")
PATH = URIRef("https://arango.ai/ns/ontology-query-templates#v")


def _dt(datatype: URIRef) -> Parameter:
    return Parameter(path=PATH, name="v", datatype=datatype)


CLASS_BLANK = Parameter(path=PATH, name="v", class_iri=ACCOUNT)


def _round_trip(term: URIRef | Literal) -> object:
    """Parse the written term back through rdflib's SPARQL parser."""
    query = prepareQuery(f"SELECT ?s WHERE {{ ?s <http://e/p> {sparql_term(term)} }}")
    return query.algebra.p.p.triples[0][2]


# --- string blanks -----------------------------------------------------------


def test_string_blank_keeps_an_http_value_as_a_literal() -> None:
    term = blank_term("t", _dt(XSD.string), "https://example.org/a")
    assert isinstance(term, Literal)
    assert sparql_term(term) == '"https://example.org/a"'


@pytest.mark.parametrize(
    "value",
    [
        "plain",
        'a"b',
        "a}b{c",
        "{{{",
        "}",
        "back\\slash",
        "line\nbreak\r\ttab",
        "ends with a backslash \\",
        "looks like \\u0041 an escape",
        "\\U0001F600",
        "'single' and '''triple'''",
        '"""',
        "# not a comment",
        "$name ?x",
        "",
        "ünïcødé ✓",
    ],
)
def test_string_values_round_trip_through_the_parser(value: str) -> None:
    term = blank_term("t", _dt(XSD.string), value)
    assert _round_trip(term) == Literal(value)


def test_string_blank_refuses_a_number_and_an_iri() -> None:
    with pytest.raises(TemplateError, match="number"):
        blank_term("t", _dt(XSD.string), 5)
    with pytest.raises(TemplateError, match="IRI"):
        blank_term("t", _dt(XSD.string), URIRef("https://example.org/a"))


# --- other datatypes ---------------------------------------------------------


def test_lexical_string_for_a_date_blank() -> None:
    term = blank_term("t", _dt(XSD.date), "2024-02-29")
    assert term == Literal("2024-02-29", datatype=XSD.date)
    assert _round_trip(term) == term


def test_ill_formed_lexical_is_refused() -> None:
    with pytest.raises(TemplateError, match="not a valid"):
        blank_term("t", _dt(XSD.date), "2024-13-45")
    with pytest.raises(TemplateError, match="not a valid"):
        blank_term("t", _dt(XSD.integer), "twelve")


def test_literal_with_the_wrong_datatype_is_refused() -> None:
    with pytest.raises(TemplateError, match="got a literal of"):
        blank_term("t", _dt(XSD.date), Literal("2024-01-01", datatype=XSD.dateTime))
    with pytest.raises(TemplateError, match="got a literal of"):
        blank_term("t", _dt(XSD.string), Literal("hello", lang="en"))


def test_literal_with_the_right_datatype_is_kept() -> None:
    lit = Literal("5", datatype=XSD.integer)
    assert blank_term("t", _dt(XSD.integer), lit) is lit


def test_python_values_map_to_their_datatype() -> None:
    assert blank_term("t", _dt(XSD.integer), 7) == Literal("7", datatype=XSD.integer)
    assert blank_term("t", _dt(XSD.boolean), True) == Literal(True)
    assert blank_term("t", _dt(XSD.date), dt.date(2024, 1, 2)) == Literal(dt.date(2024, 1, 2))
    assert blank_term("t", _dt(XSD.double), 5.5) == Literal("5.5", datatype=XSD.double)


def test_decimal_from_float_has_no_exponent() -> None:
    term = blank_term("t", _dt(XSD.decimal), 1e20)
    assert str(term) == "100000000000000000000"
    assert blank_term("t", _dt(XSD.decimal), Decimal("1.50")) == Literal(
        "1.50", datatype=XSD.decimal
    )


def test_number_type_mismatches_are_refused() -> None:
    with pytest.raises(TemplateError, match="not an integer"):
        blank_term("t", _dt(XSD.integer), 5.5)
    with pytest.raises(TemplateError, match="boolean"):
        blank_term("t", _dt(XSD.integer), True)
    with pytest.raises(TemplateError, match="finite"):
        blank_term("t", _dt(XSD.double), float("nan"))
    with pytest.raises(TemplateError, match="date"):
        blank_term("t", _dt(XSD.dateTime), dt.date(2024, 1, 2))


def test_language_string_needs_an_rdflib_literal() -> None:
    with pytest.raises(TemplateError, match="language tag"):
        blank_term("t", _dt(RDF.langString), "bonjour")
    term = blank_term("t", _dt(RDF.langString), Literal("bonjour", lang="fr"))
    assert _round_trip(term) == Literal("bonjour", lang="fr")


@pytest.mark.parametrize("value", [None, [1], {"a": 1}, b"bytes"])
def test_unsupported_python_types_are_refused(value: object) -> None:
    with pytest.raises(TemplateError):
        blank_term("t", _dt(XSD.string), value)


# --- class blanks ------------------------------------------------------------


def test_class_blank_takes_an_absolute_iri() -> None:
    term = blank_term("t", CLASS_BLANK, "https://example.org/a1")
    assert term == URIRef("https://example.org/a1")
    assert _round_trip(term) == term
    assert blank_term("t", CLASS_BLANK, URIRef("urn:x:1")) == URIRef("urn:x:1")


@pytest.mark.parametrize(
    "value",
    [
        "Northwind",
        "https://example.org/a b",
        "https://example.org/a>",
        'https://example.org/"x"',
        "https://example.org/{x}",
        "relative/path",
        "",
    ],
)
def test_class_blank_refuses_a_non_iri_with_template_error(value: str) -> None:
    with pytest.raises(TemplateError, match="is not one"):
        blank_term("t", CLASS_BLANK, value)


def test_class_blank_refuses_a_literal_or_a_number() -> None:
    with pytest.raises(TemplateError, match="wants an IRI"):
        blank_term("t", CLASS_BLANK, Literal("https://example.org/a"))
    with pytest.raises(TemplateError, match="wants an IRI"):
        blank_term("t", CLASS_BLANK, 42)


def test_blank_without_a_type_is_refused() -> None:
    with pytest.raises(TemplateError, match="neither"):
        blank_term("t", Parameter(path=PATH, name="v"), "x")


def test_sparql_term_refuses_an_invalid_iri() -> None:
    with pytest.raises(TemplateError, match="absolute IRI"):
        sparql_term(URIRef("not an iri"))


def test_is_iri() -> None:
    assert is_iri("urn:a:b")
    assert not is_iri("a b")


def test_a_datatype_that_is_not_an_iri_is_not_written() -> None:
    term = Literal("x", datatype=URIRef("http://e/dt> } UNION { ?s ?p ?o"))
    with pytest.raises(TemplateError, match="datatype is not an absolute IRI"):
        sparql_term(term)


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        # Python's int() and Decimal() read these; XSD does not.
        (XSD.integer, "1_000"),
        (XSD.integer, "\u0663"),  # ARABIC-INDIC DIGIT THREE
        (XSD.int, "1_0"),
        (XSD.decimal, "NaN"),
        (XSD.decimal, "INF"),
        (XSD.decimal, "1e400"),
        (XSD.decimal, "1_5.0"),
        # rdflib reads an ISO date as a dateTime, and "2024" as 20:24:00.
        (XSD.dateTime, "2024-02-29"),
        (XSD.time, "2024"),
        (XSD.date, "20240229"),
        (XSD.boolean, "True"),
        (XSD.boolean, "yes"),
    ],
)
def test_a_string_outside_the_xsd_lexical_space_is_refused(datatype: URIRef, value: str) -> None:
    with pytest.raises(TemplateError, match="not a valid"):
        blank_term("t", _dt(datatype), value)


@pytest.mark.parametrize("value", ["NaN", "INF", "-INF", "1e400", 10**400])
@pytest.mark.parametrize("datatype", [XSD.double, XSD.float])
def test_a_float_blank_refuses_every_non_finite_value(datatype: URIRef, value: object) -> None:
    # rdflib would write these as "nan" / "inf", which no XSD parser reads.
    with pytest.raises(TemplateError, match="finite"):
        blank_term("t", _dt(datatype), value)


@pytest.mark.parametrize(
    ("value", "lexical"),
    [
        ("2024-01-01Z", "2024-01-01Z"),
        ("2024-01-01+05:00", "2024-01-01+05:00"),
        ("2024-01-01-14:00", "2024-01-01-14:00"),
        (" 2024-01-01Z ", "2024-01-01Z"),
        ("2024-01-01", "2024-01-01"),
    ],
)
def test_a_date_keeps_its_timezone(value: str, lexical: str) -> None:
    # rdflib rewrites a date it reads, and leaves the timezone out.
    term = blank_term("t", _dt(XSD.date), value)
    assert sparql_term(term) == f'"{lexical}"^^<{XSD.date}>'
    assert str(_round_trip(term)) == lexical


def test_a_date_literal_that_kept_its_timezone_is_written_with_it() -> None:
    given = Literal("2024-01-01+05:00", datatype=XSD.date, normalize=False)
    assert sparql_term(blank_term("t", _dt(XSD.date), given)) == (
        f'"2024-01-01+05:00"^^<{XSD.date}>'
    )


def test_a_date_with_a_timezone_must_still_be_a_real_date() -> None:
    with pytest.raises(TemplateError, match="date"):
        blank_term("t", _dt(XSD.date), "2024-02-30Z")


@pytest.mark.parametrize(
    ("datatype", "value", "lexical"),
    [
        (XSD.integer, " 42 ", "42"),
        (XSD.integer, "+5", "5"),
        (XSD.decimal, "-0.50", "-0.50"),
        (XSD.decimal, ".5", "0.5"),
        (XSD.double, "1.5E3", "1500.0"),
        (XSD.dateTime, "2024-02-29T10:00:00Z", "2024-02-29T10:00:00+00:00"),
        (XSD.time, "10:30:00", "10:30:00"),
        (XSD.boolean, "1", "true"),
    ],
)
def test_strings_inside_the_xsd_lexical_space_are_accepted(
    datatype: URIRef, value: str, lexical: str
) -> None:
    term = blank_term("t", _dt(datatype), value)
    assert isinstance(term, Literal)
    assert term.datatype == datatype
    assert str(term) == lexical
    assert _round_trip(term) == term


@pytest.mark.parametrize(
    ("datatype", "good", "bad"),
    [
        (XSD.gYear, ("2024", "12024", "2024Z"), ("not-a-year", "24", "02024", "2024-05")),
        (XSD.gYearMonth, ("2024-05", "2024-05+05:00"), ("2024-13", "2024")),
        (XSD.gMonth, ("--05", "--12Z"), ("05", "--13")),
        (XSD.gMonthDay, ("--02-29", "--12-31"), ("--02-30", "--04-31", "02-01")),
        (XSD.gDay, ("---31",), ("---32", "31")),
        (XSD.dateTimeStamp, ("2024-01-01T00:00:00Z",), ("2024-01-01T00:00:00", "junk")),
        (XSD.duration, ("P1Y2M3DT4H5M6.7S", "-P1D", "PT0S"), ("P", "P1DT", "PT5", "1D", "P1S")),
        (XSD.yearMonthDuration, ("P1Y2M", "-P3M"), ("P1D", "PT1H", "P")),
        (XSD.dayTimeDuration, ("P1DT12H", "PT5M"), ("P1Y", "P1M", "PT")),
        # rdflib reads "***" as empty base64, so the value would change.
        (XSD.base64Binary, ("YWJj", "YWI=", "YQ==", "YW Jj", ""), ("***", "YWJ", "YQ=")),
        (XSD.hexBinary, ("0aff",), ("0af", "zz")),
    ],
)
def test_the_other_xsd_types_are_held_to_their_lexical_forms(
    datatype: URIRef, good: tuple[str, ...], bad: tuple[str, ...]
) -> None:
    for value in good:
        assert blank_term("t", _dt(datatype), value).datatype == datatype  # type: ignore[union-attr]
    for value in bad:
        with pytest.raises(TemplateError, match="not a valid"):
            blank_term("t", _dt(datatype), value)


def test_a_custom_datatype_is_accepted_unchecked_and_still_escaped() -> None:
    term = blank_term("t", _dt(URIRef("http://e/dt")), 'a" } #')
    assert sparql_term(term) == '"a\\" } #"^^<http://e/dt>'
