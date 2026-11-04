"""Source references to a local run file (``bam snapshot`` or holdings snapshot), shared by the agents and the Verifier.

A finding whose number comes from ``runs/<run_id>/snapshot.json`` cites it as
``runs/<run_id>/snapshot.json#<pointer>``, where ``<pointer>`` is an RFC 6901 JSON Pointer to the exact value
(``#/breadth/value``, ``#/momentum_top10/0/symbol``). The finding's ``value`` is ``canonical_value`` of the
value found there, so the Verifier can re-read the file and compare text with text, with no rounding.

The Portfolio agent (D1) cites ``runs/<run_id>/holdings.json#<pointer>`` the same way. These two file names are
the only ones a run source may name (``RUN_SOURCE_FILES``); ``parse_run_source_url`` reads either, and
``parse_snapshot_source_url`` still reads only the snapshot form.

Research only, not investment advice.
"""
from __future__ import annotations

import json
import re

SNAPSHOT_SOURCE_NAME = "bam snapshot"
SNAPSHOT_FILE = "snapshot.json"
HOLDINGS_SOURCE_NAME = "kite holdings snapshot"
HOLDINGS_FILE = "holdings.json"
# The only files under runs/<run_id>/ a finding may cite.
RUN_SOURCE_FILES = (SNAPSHOT_FILE, HOLDINGS_FILE)
# A run id is one folder name under runs/: no path separators, no "..", no "#".
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]*")
_URL = re.compile(r"runs/(?P<run_id>[^/#]+)/snapshot\.json#(?P<pointer>(/[^#]*)?)")
_RUN_URL = re.compile(r"runs/(?P<run_id>[^/#]+)/(?P<file>" + "|".join(map(re.escape, RUN_SOURCE_FILES))
                      + r")#(?P<pointer>(/[^#]*)?)")


class PointerError(LookupError):
    """A JSON Pointer is malformed or does not resolve in the document."""


def _check_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id) or ".." in run_id:
        raise ValueError(f"run id {run_id!r} is not a single runs/ folder name")
    return run_id


def _check_pointer(pointer: str) -> str:
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
        raise PointerError(f"JSON Pointer {pointer!r} must be empty or start with '/'")
    if re.search(r"~(?![01])", pointer):
        raise PointerError(f"JSON Pointer {pointer!r} has a '~' not followed by 0 or 1")
    return pointer


def escape_token(token: str) -> str:
    """One path segment for a JSON Pointer: ``~`` → ``~0``, ``/`` → ``~1`` (RFC 6901 §3)."""
    return token.replace("~", "~0").replace("/", "~1")


def snapshot_source_url(run_id: str, pointer: str) -> str:
    """``runs/<run_id>/snapshot.json#<pointer>``. The pointer is written as given, so escape keys first."""
    return f"runs/{_check_run_id(run_id)}/{SNAPSHOT_FILE}#{_check_pointer(pointer)}"


def parse_snapshot_source_url(url: str) -> tuple[str, str] | None:
    """``(run_id, pointer)`` for a snapshot source URL; None for anything else (a web link, another file).

    A URL that has the snapshot form but a bad run id or pointer raises, rather than being treated as some
    other kind of source.
    """
    m = _URL.fullmatch(url) if isinstance(url, str) else None
    if m is None:
        return None
    return _check_run_id(m["run_id"]), _check_pointer(m["pointer"])


def holdings_source_url(run_id: str, pointer: str) -> str:
    """``runs/<run_id>/holdings.json#<pointer>``. The pointer is written as given, so escape keys first."""
    return f"runs/{_check_run_id(run_id)}/{HOLDINGS_FILE}#{_check_pointer(pointer)}"


def parse_run_source_url(url: str) -> tuple[str, str, str] | None:
    """``(run_id, file, pointer)`` for a snapshot or holdings source URL; None for anything else.

    ``file`` is one of ``RUN_SOURCE_FILES``. As with ``parse_snapshot_source_url``, a URL that has the form but a
    bad run id or pointer raises.
    """
    m = _RUN_URL.fullmatch(url) if isinstance(url, str) else None
    if m is None:
        return None
    return _check_run_id(m["run_id"]), m["file"], _check_pointer(m["pointer"])


def resolve_pointer(doc, pointer: str):
    """The value at ``pointer`` in a parsed JSON document. Raises ``PointerError`` if it does not resolve."""
    node = doc
    if _check_pointer(pointer) == "":
        return node
    for raw in pointer[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if token not in node:
                raise PointerError(f"{pointer!r}: no key {token!r}")
            node = node[token]
        elif isinstance(node, list):
            # RFC 6901: a decimal index without leading zeros; "-" (past the end) never resolves.
            if not re.fullmatch(r"0|[1-9][0-9]*", token) or int(token) >= len(node):
                raise PointerError(f"{pointer!r}: {token!r} is not an index into a list of {len(node)}")
            node = node[int(token)]
        else:
            raise PointerError(f"{pointer!r}: {token!r} goes below a {type(node).__name__}")
    return node


def canonical_value(value) -> str:
    """The text a finding stores for a JSON value, the same way every time.

    Numbers use ``str`` (as ``FindingsStore`` does, a lossless round trip for floats) and text is unchanged.
    ``null``, booleans, lists and objects are compact JSON with sorted keys, so JSON null is ``"null"``, not a
    missing value.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
