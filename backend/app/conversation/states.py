"""The conversation state machine: 12 states and one explicit transition table.

Any pair absent from ``ALLOWED_TRANSITIONS`` is rejected with
``INVALID_TRANSITION``, including a state moving to itself.

Two consequences worth knowing:

* ``EXECUTING`` is reachable only from ``AWAITING_CONFIRMATION`` and
  ``PENDING_SYNC``. A spoken "haan" is therefore captured and transcribed while
  the session stays in ``AWAITING_CONFIRMATION``; routing it through
  ``UNDERSTANDING`` could never execute.
* A lost reply leaves the session in ``EXECUTING`` until the outcome is looked
  up. There is no edge to ``PENDING_SYNC``, because the command may already have
  been written and must not be presented as still sitting on the phone.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

INVALID_TRANSITION: Final = "INVALID_TRANSITION"


class ConversationState(StrEnum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    UNDERSTANDING = "UNDERSTANDING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    EXECUTING = "EXECUTING"
    COMMITTED = "COMMITTED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    PENDING_SYNC = "PENDING_SYNC"


_S = ConversationState

ALLOWED_TRANSITIONS: Final[Mapping[ConversationState, frozenset[ConversationState]]] = (
    MappingProxyType(
        {
            # Typed text, taps and photos skip the microphone.
            _S.IDLE: frozenset({_S.LISTENING, _S.UNDERSTANDING}),
            _S.LISTENING: frozenset(
                {_S.TRANSCRIBING, _S.IDLE, _S.CANCELLED, _S.FAILED, _S.PENDING_SYNC}
            ),
            _S.TRANSCRIBING: frozenset(
                {
                    _S.UNDERSTANDING,
                    _S.NEEDS_CLARIFICATION,
                    _S.CANCELLED,
                    _S.FAILED,
                    _S.PENDING_SYNC,
                }
            ),
            # IDLE: a read-only question was answered, or a request was refused.
            _S.UNDERSTANDING: frozenset(
                {
                    _S.NEEDS_CLARIFICATION,
                    _S.AWAITING_CONFIRMATION,
                    _S.IDLE,
                    _S.CANCELLED,
                    _S.FAILED,
                }
            ),
            # IDLE: the question limit was reached and a PM draft was left.
            _S.NEEDS_CLARIFICATION: frozenset(
                {
                    _S.LISTENING,
                    _S.UNDERSTANDING,
                    _S.AWAITING_CONFIRMATION,
                    _S.IDLE,
                    _S.CANCELLED,
                    _S.EXPIRED,
                    _S.FAILED,
                }
            ),
            # UNDERSTANDING: a correction, which must produce a new version.
            # PENDING_SYNC: confirmed on the phone while offline.
            _S.AWAITING_CONFIRMATION: frozenset(
                {
                    _S.EXECUTING,
                    _S.UNDERSTANDING,
                    _S.NEEDS_CLARIFICATION,
                    _S.CANCELLED,
                    _S.EXPIRED,
                    _S.FAILED,
                    _S.PENDING_SYNC,
                }
            ),
            _S.EXECUTING: frozenset({_S.COMMITTED, _S.FAILED}),
            _S.COMMITTED: frozenset({_S.IDLE, _S.LISTENING}),
            # A retry needs a fresh read-back, so it cannot jump to EXECUTING.
            _S.FAILED: frozenset(
                {_S.IDLE, _S.LISTENING, _S.UNDERSTANDING, _S.AWAITING_CONFIRMATION}
            ),
            _S.CANCELLED: frozenset({_S.IDLE, _S.LISTENING}),
            _S.EXPIRED: frozenset({_S.IDLE, _S.LISTENING, _S.UNDERSTANDING}),
            # TRANSCRIBING: queued audio. EXECUTING: queued, already confirmed
            # action. AWAITING_CONFIRMATION: the queued action went stale.
            _S.PENDING_SYNC: frozenset(
                {
                    _S.TRANSCRIBING,
                    _S.EXECUTING,
                    _S.AWAITING_CONFIRMATION,
                    _S.CANCELLED,
                    _S.EXPIRED,
                    _S.FAILED,
                }
            ),
        }
    )
)

# The table alone already blocks these. They are named so that nobody can widen
# the table by accident, and so the rejection explains itself.
PROHIBITED_TRANSITIONS: Final[Mapping[tuple[ConversationState, ConversationState], str]] = (
    MappingProxyType(
        {
            (_S.UNDERSTANDING, _S.EXECUTING): "nothing runs without read-back and an explicit yes",
            (_S.NEEDS_CLARIFICATION, _S.EXECUTING): "an answered question is not a confirmation",
            (_S.EXPIRED, _S.EXECUTING): "an expired proposal cannot be confirmed",
            (_S.CANCELLED, _S.EXECUTING): "a cancelled proposal cannot be revived",
            (_S.AWAITING_CONFIRMATION, _S.COMMITTED): "success needs a committed command",
            (_S.PENDING_SYNC, _S.COMMITTED): "queued on the phone is not recorded at the office",
            (_S.EXECUTING, _S.CANCELLED): "a running command may already have been written",
            (_S.COMMITTED, _S.CANCELLED): "a recorded entry is reversed, never cancelled",
        }
    )
)


class InvalidTransitionError(Exception):
    """Raised for every pair outside the table. ``code`` is safe for clients."""

    code: Final = INVALID_TRANSITION

    def __init__(self, source: ConversationState, target: ConversationState) -> None:
        self.source = source
        self.target = target
        self.reason = PROHIBITED_TRANSITIONS.get((source, target), "transition is not allowed")
        super().__init__(f"{self.code}: {source} -> {target} ({self.reason})")


def _verify_table() -> None:
    if set(ALLOWED_TRANSITIONS) != set(ConversationState):
        raise RuntimeError("transition table must have one row per state")
    for source, target in PROHIBITED_TRANSITIONS:
        if target in ALLOWED_TRANSITIONS[source]:
            raise RuntimeError(f"prohibited transition is allowed: {source} -> {target}")


_verify_table()


def can_transition(source: ConversationState, target: ConversationState) -> bool:
    return target in ALLOWED_TRANSITIONS[source]


def transition(source: ConversationState, target: ConversationState) -> ConversationState:
    """Return ``target`` when the move is allowed, otherwise raise."""
    if not can_transition(source, target):
        raise InvalidTransitionError(source, target)
    return target
