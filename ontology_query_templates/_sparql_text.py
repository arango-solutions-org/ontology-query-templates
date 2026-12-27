"""A token-level view of SPARQL text, so edits never reach inside a literal.

Filling a blank and nesting one template inside another are edits to the
query text. They must touch only variables and the braces of the query's own
groups, never a character inside a string literal, an IRI or a comment. This
module splits the text into tokens with those three kept opaque; callers
replace whole tokens and join the rest back unchanged.

The parser (rdflib) remains the authority on what a query means.
:func:`ontology_query_templates.check_template` cross-checks the variables
seen here against the parser's, so a template whose text this module reads
differently from the parser is refused rather than filled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ontology_query_templates.model import TemplateError

#: SPARQL 1.1 ``VARNAME`` (§19.8), as one character class.
VARNAME_CHARS = (
    "0-9A-Za-z_"
    "\u00b7\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u037d\u037f-\u1fff\u200c-\u200d"
    "\u203f-\u2040\u2070-\u218f\u2c00-\u2fef\u3001-\ud7ff\uf900-\ufdcf\ufdf0-\ufffd"
)
VARNAME_RE = re.compile(f"[{VARNAME_CHARS}]+")

_PN_CHARS_BASE = (
    "A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u037d\u037f-\u1fff"
    "\u200c-\u200d\u2070-\u218f\u2c00-\u2fef\u3001-\ud7ff\uf900-\ufdcf"
    "\ufdf0-\ufffd\U00010000-\U000effff"
)
_PN_CHARS = _PN_CHARS_BASE + "_\\-0-9\u00b7\u0300-\u036f\u203f-\u2040"

#: SPARQL 1.1 ``PN_PREFIX`` (§19.8), or the empty prefix.
_PN_PREFIX_RE = re.compile(f"(?:[{_PN_CHARS_BASE}](?:[{_PN_CHARS}.]*[{_PN_CHARS}])?)?")

#: A codepoint escape (SPARQL 1.1 §19.2), which a parser expands before it
#: reads anything else — including inside literals and IRIs.
CODEPOINT_ESCAPE_RE = re.compile(r"\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8}")

#: An absolute IRI that SPARQL's ``IRIREF`` can carry: a scheme, then no
#: space, control character or ``<>"{}|^`\``.
_IRI_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:[^<>\"{}|^`\\\x00-\x20]*")

#: One character of a word. A backslash escape in a prefixed name (SPARQL 1.1
#: ``PN_LOCAL_ESC``, plus ``\"``, which rdflib also reads) is part of the word:
#: in ``c:cost\$v`` the ``$`` starts no variable, and in ``c:a\#b`` the ``#``
#: starts no comment.
_WORD_CHARS = (
    r"(?:\\[_~.\-!$&\"'()*+,;=/?#@%]"
    r"|[^\s{}()<>\"'#?$,;.\[\]=!&|*/+^@\\])"
)

#: The prefix of a prefixed name in a word. A minus sign or a number may be
#: written right before it, and no prefix starts with one of those characters.
_WORD_PREFIX_RE = re.compile(r"(?P<lead>[-0-9.]*)(?P<prefix>[^:]*):")

_TOKEN_RE = re.compile(
    "|".join(
        (
            r"(?P<ws>\s+)",
            r"(?P<comment>#[^\r\n]*)",
            r'(?P<string>"""(?:(?:"|"")?(?:[^"\\]|\\[\s\S]))*"""'
            r"|'''(?:(?:'|'')?(?:[^'\\]|\\[\s\S]))*'''"
            r'|"(?:[^"\\\r\n]|\\[\s\S])*"'
            r"|'(?:[^'\\\r\n]|\\[\s\S])*')",
            r"(?P<iri><[^<>\"{}|^`\\\x00-\x20]*>)",
            f"(?P<var>[?$][{VARNAME_CHARS}]+)",
            r"(?P<lbrace>\{)",
            r"(?P<rbrace>\})",
            r"(?P<lparen>\()",
            r"(?P<rparen>\))",
            f"(?P<word>{_WORD_CHARS}+(?:\\.{_WORD_CHARS}+)*)",
            r"(?P<other>[\s\S])",
        )
    )
)


@dataclass(frozen=True, slots=True)
class Token:
    """One lexical piece of SPARQL text.

    ``kind`` is one of ``ws``, ``comment``, ``string``, ``iri``, ``var``,
    ``lbrace``, ``rbrace``, ``lparen``, ``rparen``, ``word`` or ``other``.
    """

    kind: str
    text: str

    @property
    def var_name(self) -> str:
        """The variable's name without its ``?`` or ``$`` sigil."""
        return self.text[1:]

    @property
    def is_blank(self) -> bool:
        """A ``$name`` variable: the form this library reserves for blanks."""
        return self.kind == "var" and self.text.startswith("$")

    @property
    def is_blank_node(self) -> bool:
        """A labelled blank node, ``_:label``."""
        return self.kind == "word" and self.text.startswith("_:")

    def is_keyword(self, keyword: str) -> bool:
        return self.kind == "word" and self.text.upper() == keyword


def is_iri(value: str) -> bool:
    """True if *value* is an absolute IRI that SPARQL can write as ``<value>``."""
    return _IRI_RE.fullmatch(value) is not None


def is_prefix_name(value: str) -> bool:
    """True if *value* can be written as the prefix in ``PREFIX value: <...>``."""
    return _PN_PREFIX_RE.fullmatch(value) is not None


def tokenize(text: str) -> list[Token]:
    """Split *text* into tokens; raise :class:`TemplateError` on an open literal."""
    tokens: list[Token] = []
    for match in _TOKEN_RE.finditer(text):
        kind = match.lastgroup
        assert kind is not None
        value = match.group()
        if kind == "other" and value in {'"', "'"}:
            raise TemplateError(f"unterminated string literal at offset {match.start()}")
        if kind == "comment" and text[match.end() : match.end() + 1] == "\r":
            if text[match.end() + 1 : match.end() + 2] != "\n":
                # SPARQL ends a comment at CR or LF; rdflib reads on to the
                # next LF. Text after a bare CR would be checked as comment
                # by the parser and then compiled as query by this layer.
                raise TemplateError(
                    f"comment at offset {match.start()} ends at a carriage return "
                    "with no line feed after it; end comments with LF or CRLF"
                )
        tokens.append(Token(kind, value))
    return tokens


def render(tokens: list[Token]) -> str:
    """Join *tokens* back into text, dropping comments.

    Comments are dropped so that nesting a template never leaves a closing
    brace on the same line as a comment, where it would be read as comment.
    """
    return "".join(t.text for t in tokens if t.kind != "comment")


def significant(tokens: list[Token], start: int = 0) -> int:
    """Index of the first token at or after *start* that is not space or comment."""
    i = start
    while i < len(tokens) and tokens[i].kind in {"ws", "comment"}:
        i += 1
    return i


def prologue(tokens: list[Token]) -> tuple[dict[str, str], bool, int]:
    """Read leading ``PREFIX`` / ``BASE`` declarations.

    Returns the declared prefixes, whether a ``BASE`` was seen, and the index
    of the first token after the prologue.
    """
    prefixes: dict[str, str] = {}
    has_base = False
    i = significant(tokens)
    while i < len(tokens):
        tok = tokens[i]
        if tok.is_keyword("BASE"):
            has_base = True
            i = significant(tokens, significant(tokens, i + 1) + 1)
            continue
        if tok.is_keyword("PREFIX"):
            name_at = significant(tokens, i + 1)
            iri_at = significant(tokens, name_at + 1)
            if (
                name_at >= len(tokens)
                or iri_at >= len(tokens)
                or not tokens[name_at].text.endswith(":")
                or tokens[iri_at].kind != "iri"
            ):
                raise TemplateError("malformed PREFIX declaration")
            prefixes[tokens[name_at].text[:-1]] = tokens[iri_at].text[1:-1]
            i = significant(tokens, iri_at + 1)
            continue
        break
    return prefixes, has_base, i


def one_prefix_per_namespace(text: str) -> str:
    """The query *text* with each namespace written with one prefix.

    SPARQL lets two prefixes name one namespace; rdflib forgets all but the last
    of them and then cannot read the others. Names keep the first prefix
    declared. *text* comes back as it is when no namespace has two. It must not
    hold a ``BASE``, which :func:`check_template` refuses.
    """
    tokens = tokenize(text)
    declared, _has_base, body_at = prologue(tokens)
    first: dict[str, str] = {}
    for prefix, namespace in declared.items():
        first.setdefault(namespace, prefix)
    if len(first) == len(declared):
        return text
    out = [Token("other", f"PREFIX {p}: <{namespace}>\n") for namespace, p in first.items()]
    for tok in tokens[body_at:]:
        name = _WORD_PREFIX_RE.match(tok.text) if tok.kind == "word" else None
        if name is None or name["prefix"] not in declared:
            out.append(tok)
            continue
        if out[-1].kind == "var":
            out.append(Token("ws", " "))  # ``?s:p`` must not become ``?sc:p``
        prefix = first[declared[name["prefix"]]]
        out.append(Token("word", f"{name['lead']}{prefix}:{tok.text[name.end():]}"))
    return render(out)


def bound_is_true(tokens: list[Token], filled: set[str]) -> list[Token]:
    """*tokens* with ``BOUND($v)`` written as ``(true)`` for each *filled* blank.

    ``BOUND`` takes a variable, so it cannot hold the value of a filled blank.
    A blank an inner template fills becomes a variable, but it counts as bound
    all the same: were ``BOUND`` false where that variable has no value,
    ``FILTER(!BOUND($v) || ?x = $v)`` would let every row through. The
    parentheses are needed: ``FILTER BOUND($v)`` parses, ``FILTER true`` does not.
    """
    out: list[Token] = []
    i = 0
    while i < len(tokens):
        if tokens[i].is_keyword("BOUND"):
            open_at = significant(tokens, i + 1)
            var_at = significant(tokens, open_at + 1)
            close_at = significant(tokens, var_at + 1)
            if (
                close_at < len(tokens)
                and tokens[open_at].kind == "lparen"
                and tokens[var_at].is_blank
                and tokens[var_at].var_name in filled
                and tokens[close_at].kind == "rparen"
            ):
                out.append(Token("other", "(true)"))
                i = close_at + 1
                continue
        out.append(tokens[i])
        i += 1
    return out


def select_index(tokens: list[Token], start: int = 0) -> int:
    """Index of the query's top-level ``SELECT`` keyword."""
    i = significant(tokens, start)
    if i >= len(tokens) or not tokens[i].is_keyword("SELECT"):
        raise TemplateError("query does not start with SELECT after its prologue")
    return i


def where_open(tokens: list[Token], select_at: int) -> int:
    """Index of the ``{`` that opens the WHERE group of the SELECT at *select_at*.

    ``WHERE`` itself is optional in SPARQL; the group is the first ``{`` that
    is not inside the parentheses of a projected expression.
    """
    paren = 0
    for i in range(select_at + 1, len(tokens)):
        kind = tokens[i].kind
        if kind == "lparen":
            paren += 1
        elif kind == "rparen":
            paren -= 1
        elif kind == "lbrace" and paren == 0:
            return i
    raise TemplateError("SELECT has no WHERE group")


def matching_brace(tokens: list[Token], open_at: int) -> int:
    """Index of the ``}`` that closes the ``{`` at *open_at*."""
    depth = 0
    for i in range(open_at, len(tokens)):
        kind = tokens[i].kind
        if kind == "lbrace":
            depth += 1
        elif kind == "rbrace":
            depth -= 1
            if depth == 0:
                return i
    raise TemplateError("unbalanced braces")


def sub_select_spans(tokens: list[Token], top_select_at: int) -> list[tuple[int, int]]:
    """``(open, close)`` brace indexes of every group that holds a sub-query."""
    spans: list[tuple[int, int]] = []
    for i in range(top_select_at + 1, len(tokens)):
        if not tokens[i].is_keyword("SELECT"):
            continue
        j = i - 1
        while j >= 0 and tokens[j].kind in {"ws", "comment"}:
            j -= 1
        if j < 0 or tokens[j].kind != "lbrace":
            raise TemplateError("a sub-query SELECT must open its own group")
        spans.append((j, matching_brace(tokens, j)))
    return spans


def var_names(tokens: list[Token]) -> tuple[set[str], set[str]]:
    """Names written as ``$name`` and names written as ``?name``."""
    dollar = {t.var_name for t in tokens if t.is_blank}
    question = {t.var_name for t in tokens if t.kind == "var" and not t.is_blank}
    return dollar, question


def blank_node_labels(tokens: list[Token]) -> set[str]:
    """Labels written as ``_:label``, without the ``_:``."""
    return {t.text[2:] for t in tokens if t.is_blank_node}
