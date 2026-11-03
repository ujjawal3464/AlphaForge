"""Shared wording rules for agent output: the one banned-word list and the disclaimer (CLAUDE.md hard rule 5).

``BANNED_WORDS`` is buy/sell wording that never appears in a finding's claim or in a brief. The BAM Tracker (C4)
tests its claims against it, and the Verifier (C5) rejects claims and blocks briefs that contain an entry, matched
as a whole word or phrase, case-insensitive (``verifier.banned_words_in``). The list lived in both modules until
C7 moved it here; it is unchanged.

``DISCLAIMER`` is the line every report, brief and system prompt ends with. It is the same text as
``cli.DISCLAIMER``, kept here so agent modules need not import the CLI (and with it pandas); a test keeps the two
equal.

Research only, not investment advice.
"""
from __future__ import annotations

BANNED_WORDS = ("buy", "sell", "recommend", "target price", "should", "accumulate", "exit")

DISCLAIMER = "Research only, not investment advice. Past results don't predict future returns."
