"""Which statements this server runs: one at a time, and only one that reads.

A guard against accidents, and against a model that writes more than it was asked to. Ranger is the security boundary.
The statement is read with a SQL tokenizer, so that a quote or a comment cannot hide what the statement is, and so
that the text sent to Impala is the caller's own, not a copy with pieces cut out of it.
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot.errors import TokenError
from sqlglot.tokens import TokenType

from ..errors import QueryRejected
from ..messages import DEFAULTS

DIALECT = "hive"
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
READS = ("select", "with", "show", "describe", "explain")
QUERIES = ("select", "with")   # these read the rows of tables: what the result policies look at
# What makes a writing statement out of one that starts like a query. Impala takes WITH ... INSERT and WITH ... UPSERT.
# All of these are reserved words in Impala: outside quotes they cannot be the name of a column.
WRITES = frozenset({"insert", "upsert", "update", "delete", "merge", "create", "drop", "alter", "truncate", "load",
                    "refresh", "invalidate", "compute", "grant", "revoke"})
QUOTED = (TokenType.STRING, TokenType.IDENTIFIER)
LONGEST_STATEMENT = 200_000   # characters; far above any statement a person or a model writes


def check_identifier(name: str, what: str) -> str:
    if not IDENTIFIER_RE.match(name or ""):
        raise QueryRejected(f"invalid {what} name: {name!r}")
    return name


def _tokens(sql: str) -> list:
    try:
        return sqlglot.tokenize(sql or "", read=DIALECT)
    except TokenError:
        raise QueryRejected(DEFAULTS["query.unreadable"], "query.unreadable") from None


def kind(statement: str) -> str:
    """The word a statement starts with, in lower case: "select", "with", "show", ... Empty for an empty statement."""
    tokens = _tokens(statement)
    return tokens[0].text.lower() if tokens else ""


def check_read_only(sql: str) -> str:
    """Accept one statement that reads, and return it without the comments and semicolons around it."""
    if len(sql or "") > LONGEST_STATEMENT:
        raise QueryRejected(f"the statement is longer than {LONGEST_STATEMENT} characters")
    tokens = _tokens(sql)
    while tokens and tokens[-1].token_type == TokenType.SEMICOLON:
        tokens.pop()
    if not tokens:
        raise QueryRejected("empty query")
    if any(token.token_type == TokenType.SEMICOLON for token in tokens):
        raise QueryRejected(DEFAULTS["query.single_statement"], "query.single_statement")
    first = tokens[0].text.lower()
    if first not in READS:
        raise QueryRejected(DEFAULTS["query.read_only"], "query.read_only")
    if first in QUERIES:
        for index, token in enumerate(tokens[1:], start=1):
            if token.token_type in QUOTED or token.text.lower() not in WRITES:
                continue
            is_function = index + 1 < len(tokens) and tokens[index + 1].token_type == TokenType.L_PAREN   # truncate(x, 2)
            if not is_function:
                raise QueryRejected(DEFAULTS["query.read_only"], "query.read_only")
    return sql[tokens[0].start:tokens[-1].end + 1]
