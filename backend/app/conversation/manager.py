"""Orchestrates one conversation: hear, ask, read back, confirm, record.

The model proposes a candidate; only this module can dispatch a command, and
only after ``check_confirmation`` returns no failures. All time comparisons use
the server clock, never a timestamp sent by the phone.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Final
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.conversation.dtos import (
    Clarification,
    CommandEnvelope,
    CommandOutcome,
    Confirmation,
    ConfirmationMethod,
    ConversationSettings,
    Language,
    OutcomeStatus,
    PartDraft,
    PendingAction,
    PendingActionStatus,
    Principal,
    SessionSnapshot,
    SlotName,
    SlotProvenance,
    StrictModel,
    compute_payload_hash,
    new_action_expiry,
)
from app.conversation.policy import (
    MAX_FAILED_ANSWERS,
    MAX_QUESTIONS,
    ConfirmationFailure,
    Interpreter,
    Scope,
    build_payload,
    build_question,
    check_confirmation,
    must_refuse_finance,
    readback_lines,
)
from app.conversation.ports import (
    ClockPort,
    CommandExecutorPort,
    ConcurrentUpdateError,
    DraftInboxPort,
    MasterDataPort,
    PendingActionStorePort,
    PermissionPort,
    RuleCheckPort,
    SessionStorePort,
)
from app.conversation.states import ConversationState, transition
from app.conversation.templates import PHRASE_BOOK, PhraseKey, RenderedPhrase
from app.conversation.yes_matcher import ReplyKind, match_reply
from app.infrastructure.ai.ports import (
    AIError,
    ExtractionKind,
    ExtractionPort,
    ExtractionRequest,
    Media,
    MediaRejectedError,
    MediaTooLongError,
    audio_seconds,
)
from app.infrastructure.ai.schemas import TurnCandidate, TurnIntent

logger = logging.getLogger(__name__)
S = ConversationState
_OPEN_FOR_NEW_NOTE: Final = frozenset(
    {S.IDLE, S.LISTENING, S.COMMITTED, S.FAILED, S.CANCELLED, S.EXPIRED}
)

_HAS_OUTCOME: Final = frozenset(
    {S.EXECUTING, S.COMMITTED, S.FAILED, S.CANCELLED, S.EXPIRED, S.PENDING_SYNC}
)


def _is_bare_reply(text: str) -> bool:
    """A late or repeated "haan" is not a new note.

    Treating it as one would answer "Record nahi hua" just after a success and
    push the user into recording the same thing twice.
    """
    reply = match_reply(text)
    return reply.kind is not ReplyKind.UNCLEAR and reply.edit_text is None


def _first_to_handle(failures: tuple[ConfirmationFailure, ...]) -> ConfirmationFailure:
    """An expired proposal ends as expired, whatever else is also wrong with it."""
    fatal = {ConfirmationFailure.WRONG_OWNER, ConfirmationFailure.NOT_ACTIVE}
    if ConfirmationFailure.EXPIRED in failures and fatal.isdisjoint(failures):
        return ConfirmationFailure.EXPIRED
    return failures[0]


class SessionAccessError(Exception):
    """Unknown session, or one belonging to someone else. Report both as 404."""


class ActionView(StrictModel):
    """What the client must echo back to confirm."""

    action_id: str
    version: int
    payload_hash: str
    expires_at: datetime
    lines: tuple[str, ...]


class TurnReply(StrictModel):
    session_id: str
    state: ConversationState
    speech: tuple[RenderedPhrase, ...]
    action: ActionView | None = None
    clarification: Clarification | None = None
    question_for_help: str | None = None

    @property
    def text(self) -> str:
        return " ".join(phrase.text for phrase in self.speech)


class ConversationManager:
    def __init__(
        self,
        *,
        settings: ConversationSettings,
        clock: ClockPort,
        sessions: SessionStorePort,
        actions: PendingActionStorePort,
        master: MasterDataPort,
        permissions: PermissionPort,
        rules: RuleCheckPort,
        executor: CommandExecutorPort,
        drafts: DraftInboxPort,
        extractor: ExtractionPort,
        site_timezone: str = "Asia/Kolkata",
        new_id: Callable[[], str] = lambda: uuid4().hex,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._sessions = sessions
        self._actions = actions
        self._master = master
        self._permissions = permissions
        self._rules = rules
        self._executor = executor
        self._drafts = drafts
        self._extractor = extractor
        self._zone = ZoneInfo(site_timezone)
        self._new_id = new_id

    # -- session plumbing -------------------------------------------------------

    async def start(self, principal: Principal, *, site_id: str, language: Language) -> TurnReply:
        session = SessionSnapshot(
            session_id=self._new_id(),
            org_id=principal.org_id,
            user_id=principal.user_id,
            site_id=site_id,
            language=language,
            updated_at=self._clock.now(),
        )
        await self._sessions.create(session)
        return self._reply(session, self._say(session, PhraseKey.NEXT_PROMPT))

    async def _load(self, principal: Principal, session_id: str) -> SessionSnapshot:
        session = await self._sessions.get(org_id=principal.org_id, session_id=session_id)
        if (
            session is None
            or session.org_id != principal.org_id
            or session.user_id != principal.user_id
            or session.site_id is None
        ):
            raise SessionAccessError("session not found")
        return session

    async def _move(
        self, session: SessionSnapshot, *path: ConversationState, **changes: object
    ) -> SessionSnapshot:
        """Walk legal transitions, then persist once with compare-and-swap."""
        state = session.state
        for target in path:
            state = transition(state, target)
        updated = SessionSnapshot.model_validate(
            dict(session)
            | changes
            | {
                "state": state,
                "revision": session.revision + 1,
                "updated_at": self._clock.now(),
            }
        )
        await self._sessions.save(updated, expected_revision=session.revision)
        return updated

    def _today(self) -> date:
        return self._clock.now().astimezone(self._zone).date()

    def _interpreter(self, principal: Principal, session: SessionSnapshot) -> Interpreter:
        assert session.site_id is not None
        return Interpreter(
            self._master, Scope(principal=principal, site_id=session.site_id, today=self._today())
        )

    @staticmethod
    def _say(session: SessionSnapshot, key: PhraseKey) -> RenderedPhrase:
        return PHRASE_BOOK.render(key, session.language)

    @staticmethod
    def _reply(
        session: SessionSnapshot,
        *speech: RenderedPhrase,
        action: ActionView | None = None,
        question_for_help: str | None = None,
    ) -> TurnReply:
        return TurnReply(
            session_id=session.session_id,
            state=session.state,
            speech=speech,
            action=action,
            clarification=session.pending_clarification,
            question_for_help=question_for_help,
        )

    def _outcome(self, session: SessionSnapshot, *before: RenderedPhrase) -> TurnReply:
        message = PHRASE_BOOK.render_outcome(session.state, session.language)
        return self._reply(session, *before, message.outcome, message.next_prompt)

    # -- incoming speech and text -------------------------------------------------

    async def listen(self, principal: Principal, session_id: str) -> TurnReply:
        """The microphone opened. Confirmation replies keep their state."""
        session = await self._load(principal, session_id)
        if session.state in _OPEN_FOR_NEW_NOTE and session.state is not S.LISTENING:
            session = await self._move(session, S.LISTENING, **_CLEARED)
        return self._reply(session)

    async def hear_audio(self, principal: Principal, session_id: str, media: Media) -> TurnReply:
        """Handle one short recording in whatever state the session is in."""
        received_at = self._clock.now()
        session = await self._load(principal, session_id)
        if session.state in {S.EXECUTING, S.PENDING_SYNC}:
            return self._outcome(session)
        if session.state in {S.TRANSCRIBING, S.UNDERSTANDING}:
            return self._reply(session)
        try:
            began_at = received_at - timedelta(seconds=audio_seconds(media) or 0)
        except MediaRejectedError:
            began_at = received_at
        if session.state is S.AWAITING_CONFIRMATION:
            # Transcribed without leaving the state; see states.py.
            candidate, problem = await self._transcribe(session, media=media)
            if candidate is None:
                return self._reply(session, self._say(session, problem))
            return await self._answer_readback(
                principal, session, candidate.transcript, received_at, began_at
            )
        if session.state is S.NEEDS_CLARIFICATION:
            session = await self._move(session, S.LISTENING, S.TRANSCRIBING)
        else:
            path = (
                (S.TRANSCRIBING,)
                if session.state is S.LISTENING
                else (
                    S.LISTENING,
                    S.TRANSCRIBING,
                )
            )
            session = await self._move(session, *path, **_CLEARED)
        candidate, problem = await self._transcribe(session, media=media)
        asking = session.pending_clarification is not None
        if candidate is None:
            if asking:
                return await self._answer_failed(principal, session, S.NEEDS_CLARIFICATION)
            session = await self._move(session, S.FAILED)
            return self._outcome(session, self._say(session, problem))
        session = await self._move(session, S.UNDERSTANDING)
        if asking:
            return await self._answer_question(
                principal, session, candidate.transcript, SlotProvenance.SPOKEN
            )
        return await self._new_note(principal, session, candidate)

    async def hear_text(self, principal: Principal, session_id: str, text: str) -> TurnReply:
        """Typed input follows the same path as speech, without the microphone."""
        received_at = self._clock.now()
        session = await self._load(principal, session_id)
        if session.state in {S.EXECUTING, S.PENDING_SYNC}:
            return self._outcome(session)
        if session.state in {S.TRANSCRIBING, S.UNDERSTANDING}:
            return self._reply(session)
        if session.state is S.AWAITING_CONFIRMATION:
            return await self._answer_readback(principal, session, text, received_at, received_at)
        if session.state is S.NEEDS_CLARIFICATION:
            session = await self._move(session, S.UNDERSTANDING)
            return await self._answer_question(principal, session, text, SlotProvenance.SPOKEN)
        if session.state in _HAS_OUTCOME and _is_bare_reply(text):
            return self._outcome(session)
        path = (S.UNDERSTANDING,) if session.state is S.IDLE else (S.IDLE, S.UNDERSTANDING)
        session = await self._move(session, *path, **_CLEARED)
        candidate, problem = await self._transcribe(session, text=text)
        if candidate is None:
            session = await self._move(session, S.FAILED)
            return self._outcome(session, self._say(session, problem))
        # The user's own text is the transcript; a model may not rewrite it.
        candidate = candidate.model_copy(update={"transcript": text})
        return await self._new_note(principal, session, candidate)

    async def choose(self, principal: Principal, session_id: str, value: str) -> TurnReply:
        """A tapped choice or a keypad number."""
        session = await self._load(principal, session_id)
        if session.state is not S.NEEDS_CLARIFICATION:
            return self._reply(session)
        session = await self._move(session, S.UNDERSTANDING)
        return await self._answer_question(principal, session, value, SlotProvenance.TAPPED)

    async def _transcribe(
        self, session: SessionSnapshot, *, media: Media | None = None, text: str | None = None
    ) -> tuple[TurnCandidate | None, PhraseKey]:
        try:
            result = await self._extractor.extract(
                ExtractionRequest(
                    kind=ExtractionKind.TURN, language=session.language, media=media, text=text
                )
            )
        except MediaTooLongError:
            return None, PhraseKey.ERROR_TOO_LONG
        except (AIError, ValueError) as error:
            logger.warning("turn extraction failed: %s", type(error).__name__)
            return None, PhraseKey.ERROR_NOT_HEARD
        candidate = result.candidate
        if (
            not isinstance(candidate, TurnCandidate)
            or not candidate.speech_clear
            or not candidate.transcript.strip()
        ):
            return None, PhraseKey.ERROR_NOT_HEARD
        return candidate, PhraseKey.ERROR_NOT_HEARD

    # -- understanding --------------------------------------------------------------

    async def _new_note(
        self, principal: Principal, session: SessionSnapshot, candidate: TurnCandidate
    ) -> TurnReply:
        if _is_bare_reply(candidate.transcript):
            session = await self._move(session, S.IDLE)
            return self._reply(session, self._say(session, PhraseKey.NEXT_PROMPT))
        if must_refuse_finance(principal.role, candidate.transcript):
            session = await self._move(session, S.IDLE)
            return self._reply(
                session,
                self._say(session, PhraseKey.REFUSE_FINANCE),
                self._say(session, PhraseKey.NEXT_PROMPT),
            )
        if candidate.intent is not TurnIntent.RECORD or not candidate.parts:
            session = await self._move(session, S.IDLE)
            return self._reply(
                session,
                self._say(session, PhraseKey.NEXT_PROMPT),
                question_for_help=candidate.transcript,
            )
        heard = await self._interpreter(principal, session).interpret(candidate)
        if not heard.drafts:
            session = await self._move(session, S.FAILED)
            return self._outcome(session, self._say(session, PhraseKey.ERROR_NOT_HEARD))
        return await self._advance(
            principal, session, heard.drafts, not_included=heard.not_included
        )

    async def _advance(
        self,
        principal: Principal,
        session: SessionSnapshot,
        drafts: tuple[PartDraft, ...],
        *,
        not_included: tuple[str, ...] | None = None,
        previous: PendingAction | None = None,
    ) -> TurnReply:
        """From UNDERSTANDING: ask the next question, or propose and read back."""
        if not_included is None:
            not_included = session.not_included
        interpreter = self._interpreter(principal, session)
        question = await build_question(interpreter, drafts, failed_attempts=0)
        if question is not None:
            if previous is not None:
                # The user rejected this version, so it must stop being confirmable.
                await self._close(previous, PendingActionStatus.CANCELLED)
            if session.questions_asked >= MAX_QUESTIONS:
                return await self._leave_draft(principal, session, drafts)
            session = await self._move(
                session,
                S.NEEDS_CLARIFICATION,
                drafts=drafts,
                not_included=not_included,
                active_action_id=None,
                pending_clarification=question,
                clarification_expires_at=self._clarify_deadline(),
                questions_asked=session.questions_asked + 1,
                failed_attempts=0,
            )
            return self._reply(session, *self._question_speech(session))
        return await self._propose(principal, session, drafts, not_included, previous)

    def _clarify_deadline(self) -> datetime:
        return self._clock.now() + timedelta(seconds=self._settings.clarify_ttl_seconds)

    def _question_speech(self, session: SessionSnapshot) -> tuple[RenderedPhrase, ...]:
        question = session.pending_clarification
        assert question is not None
        draft = session.drafts[question.part_index]
        key = PhraseKey(question.phrase_key)
        speech: list[RenderedPhrase] = []
        if len(session.drafts) > 1:
            speech.append(
                PHRASE_BOOK.render(PhraseKey.CLARIFY_ABOUT, session.language, clause=draft.clause)
            )
        if key is PhraseKey.CLARIFY_UNIT:
            count = draft.value(SlotName.COUNT)
            speech.append(PHRASE_BOOK.render(key, session.language, value=count or draft.clause))
        else:
            speech.append(PHRASE_BOOK.render(key, session.language))
        if question.use_keypad:
            speech.append(self._say(session, PhraseKey.CLARIFY_KEYPAD))
        return tuple(speech)

    async def _answer_question(
        self,
        principal: Principal,
        session: SessionSnapshot,
        text: str,
        how: SlotProvenance,
    ) -> TurnReply:
        """Session is in UNDERSTANDING with a question outstanding."""
        question, deadline = session.pending_clarification, session.clarification_expires_at
        assert question is not None and deadline is not None
        if self._clock.now() >= deadline:
            session = await self._move(session, S.NEEDS_CLARIFICATION, S.EXPIRED, **_CLEARED)
            return self._outcome(session)
        if how is SlotProvenance.SPOKEN:
            reply = match_reply(text)
            if reply.kind is ReplyKind.NO_STOP and reply.edit_text is None:
                session = await self._move(session, S.CANCELLED, **_CLEARED)
                return self._outcome(session)
            if reply.kind is ReplyKind.REPEAT:
                session = await self._move(session, S.NEEDS_CLARIFICATION)
                return self._reply(session, *self._question_speech(session))
        index = question.part_index
        updated = await self._interpreter(principal, session).answer(
            session.drafts[index], question.slot, text, how
        )
        if updated is None:
            return await self._answer_failed(principal, session, S.NEEDS_CLARIFICATION)
        drafts = tuple(updated if i == index else d for i, d in enumerate(session.drafts))
        return await self._advance(principal, session, drafts)

    async def _answer_failed(
        self, principal: Principal, session: SessionSnapshot, target: ConversationState
    ) -> TurnReply:
        """Two failed answers open the keypad; failing there leaves a PM draft."""
        failures = session.failed_attempts + 1
        if failures > MAX_FAILED_ANSWERS:
            if session.state is S.TRANSCRIBING:
                session = await self._move(session, S.UNDERSTANDING)
            return await self._leave_draft(principal, session, session.drafts)
        question = await build_question(
            self._interpreter(principal, session), session.drafts, failed_attempts=failures
        )
        session = await self._move(
            session,
            target,
            pending_clarification=question,
            clarification_expires_at=self._clarify_deadline(),
            failed_attempts=failures,
        )
        return self._reply(session, *self._question_speech(session))

    async def _leave_draft(
        self, principal: Principal, session: SessionSnapshot, drafts: tuple[PartDraft, ...]
    ) -> TurnReply:
        assert session.site_id is not None
        await self._drafts.leave_for_pm(
            principal=principal,
            site_id=session.site_id,
            session_id=session.session_id,
            drafts=drafts,
        )
        session = await self._move(session, S.IDLE, **_CLEARED)
        return self._reply(
            session,
            self._say(session, PhraseKey.CLARIFY_PM_DRAFT),
            self._say(session, PhraseKey.NEXT_PROMPT),
        )

    # -- proposing --------------------------------------------------------------------

    async def _propose(
        self,
        principal: Principal,
        session: SessionSnapshot,
        drafts: tuple[PartDraft, ...],
        not_included: tuple[str, ...],
        previous: PendingAction | None,
    ) -> TurnReply:
        assert session.site_id is not None
        payload = build_payload(drafts, session.site_id)
        refusal: PhraseKey | None = None
        if not await self._permissions.may_execute(principal=principal, payload=payload):
            refusal = PhraseKey.REFUSE_PERMISSION
        elif await self._rules.violations(principal=principal, payload=payload):
            refusal = PhraseKey.REFUSE_RULES
        if refusal is not None:
            if previous is not None:
                await self._close(previous, PendingActionStatus.CANCELLED)
            session = await self._move(session, S.FAILED, **_CLEARED)
            return self._outcome(session, self._say(session, refusal))
        now = self._clock.now()
        action = PendingAction(
            action_id=self._new_id(),
            session_id=session.session_id,
            org_id=session.org_id,
            user_id=session.user_id,
            version=previous.version + 1 if previous else 1,
            supersedes_action_id=previous.action_id if previous else None,
            payload=payload,
            payload_hash=compute_payload_hash(payload),
            created_at=now,
            expires_at=new_action_expiry(now),
        )
        if previous is None:
            await self._actions.create(action)
        else:
            await self._actions.supersede(previous_action_id=previous.action_id, replacement=action)
        session = await self._move(
            session,
            S.AWAITING_CONFIRMATION,
            drafts=drafts,
            not_included=not_included,
            active_action_id=action.action_id,
            pending_clarification=None,
            clarification_expires_at=None,
            failed_attempts=0,
        )
        return self._read_back(session, action)

    def _read_back(self, session: SessionSnapshot, action: PendingAction) -> TurnReply:
        lines = readback_lines(session.drafts, session.language, self._today())
        speech = [
            PHRASE_BOOK.render(PhraseKey.LINE_NOT_INCLUDED, session.language, clause=clause)
            for clause in session.not_included
        ]
        speech.append(
            PHRASE_BOOK.render_readback(session.language, lines, corrected=action.version > 1)
        )
        view = ActionView(
            action_id=action.action_id,
            version=action.version,
            payload_hash=action.payload_hash,
            expires_at=action.expires_at,
            lines=lines,
        )
        return self._reply(session, *speech, action=view)

    async def readback_complete(
        self,
        principal: Principal,
        session_id: str,
        *,
        action_id: str,
        version: int,
        payload_hash: str,
    ) -> bool:
        """The phone finished playing this exact version.

        Starts the ``CONFIRM_TTL_SECONDS`` window, once. A TTS error must not
        call this. Returns whether the event was accepted.
        """
        session = await self._load(principal, session_id)
        action = await self._active(session)
        now = self._clock.now()
        if (
            action is None
            or session.state is not S.AWAITING_CONFIRMATION
            or (action.action_id, action.version, action.payload_hash)
            != (action_id, version, payload_hash)
            or action.status is not PendingActionStatus.ACTIVE
            or now >= action.expires_at
        ):
            return False
        return await self._actions.mark_readback_done(
            org_id=session.org_id,
            action_id=action_id,
            done_at=now,
            expires_at=now + timedelta(seconds=self._settings.confirm_ttl_seconds),
        )

    async def _active(self, session: SessionSnapshot) -> PendingAction | None:
        if session.active_action_id is None:
            return None
        return await self._actions.get(org_id=session.org_id, action_id=session.active_action_id)

    async def _close(self, action: PendingAction, status: PendingActionStatus) -> bool:
        return await self._actions.close(
            org_id=action.org_id,
            action_id=action.action_id,
            version=action.version,
            status=status,
        )

    # -- answering the read-back --------------------------------------------------------

    async def _answer_readback(
        self,
        principal: Principal,
        session: SessionSnapshot,
        utterance: str,
        received_at: datetime,
        began_at: datetime,
    ) -> TurnReply:
        action = await self._active(session)
        if action is None:
            raise SessionAccessError("the proposal no longer exists")
        reply = match_reply(utterance)
        if reply.kind is ReplyKind.YES:
            confirmation = Confirmation(
                action_id=action.action_id,
                version=action.version,
                payload_hash=action.payload_hash,
                method=ConfirmationMethod.VOICE,
                utterance=utterance,
                confirmed_at=received_at,
            )
            return await self._confirm(principal, session, action, confirmation, began_at)
        if received_at >= action.expires_at:
            return await self._expire(session, action)
        if reply.kind is ReplyKind.REPEAT:
            return self._read_back(session, action)
        if reply.edit_text is not None:
            return await self._correct(principal, session, action, reply.edit_text)
        if reply.kind is ReplyKind.NO_STOP:
            return await self._cancel(session, action)
        if reply.kind is ReplyKind.YES_PLUS_EDIT:
            return await self._ask_change_again(principal, session, action)
        return self._reply(
            session,
            self._say(session, PhraseKey.CONFIRM_UNCLEAR),
            action=self._view(session, action),
        )

    def _view(self, session: SessionSnapshot, action: PendingAction) -> ActionView | None:
        return self._read_back(session, action).action

    async def _correct(
        self,
        principal: Principal,
        session: SessionSnapshot,
        action: PendingAction,
        edit_text: str,
    ) -> TurnReply:
        drafts = await self._interpreter(principal, session).correct(session.drafts, edit_text)
        if drafts is None:
            return await self._ask_change_again(principal, session, action)
        session = await self._move(session, S.UNDERSTANDING)
        return await self._advance(principal, session, drafts, previous=action)

    async def _ask_change_again(
        self, principal: Principal, session: SessionSnapshot, action: PendingAction
    ) -> TurnReply:
        """The user wants a change we could not place.

        The old version is replaced by an identical one without a completed
        read-back, so a stray "haan" cannot approve what was just disputed.
        """
        session = await self._move(session, S.UNDERSTANDING)
        reply = await self._propose(
            principal, session, session.drafts, session.not_included, action
        )
        if reply.state is not S.AWAITING_CONFIRMATION:
            return reply
        again = self._say(session, PhraseKey.CONFIRM_SAY_CHANGE_AGAIN)
        return reply.model_copy(update={"speech": (again, *reply.speech)})

    async def tap_confirm(
        self,
        principal: Principal,
        session_id: str,
        *,
        action_id: str,
        version: int,
        payload_hash: str,
    ) -> TurnReply:
        received_at = self._clock.now()
        session = await self._load(principal, session_id)
        if session.state in {S.EXECUTING, S.COMMITTED, S.FAILED, S.CANCELLED, S.EXPIRED}:
            return self._outcome(session)
        action = await self._active(session)
        if session.state is not S.AWAITING_CONFIRMATION or action is None:
            return self._reply(session)
        confirmation = Confirmation(
            action_id=action_id,
            version=version,
            payload_hash=payload_hash,
            method=ConfirmationMethod.TAP,
            confirmed_at=received_at,
        )
        return await self._confirm(principal, session, action, confirmation, received_at)

    async def tap_cancel(self, principal: Principal, session_id: str) -> TurnReply:
        """Stop, where stopping is still truthful. A running command cannot stop."""
        session = await self._load(principal, session_id)
        if session.state in {S.EXECUTING, S.COMMITTED, S.FAILED, S.CANCELLED, S.EXPIRED}:
            return self._outcome(session)
        if session.state is S.IDLE:
            return self._reply(session, self._say(session, PhraseKey.NEXT_PROMPT))
        return await self._cancel(session, await self._active(session))

    async def _cancel(self, session: SessionSnapshot, action: PendingAction | None) -> TurnReply:
        if action is not None and not await self._close(action, PendingActionStatus.CANCELLED):
            return self._outcome(await self._reload(session))
        session = await self._move(session, S.CANCELLED, **_CLEARED)
        return self._outcome(session)

    async def _expire(self, session: SessionSnapshot, action: PendingAction) -> TurnReply:
        await self._close(action, PendingActionStatus.EXPIRED)
        session = await self._move(session, S.EXPIRED, **_CLEARED)
        return self._outcome(session)

    async def _reload(self, session: SessionSnapshot) -> SessionSnapshot:
        fresh = await self._sessions.get(org_id=session.org_id, session_id=session.session_id)
        if fresh is None:
            raise SessionAccessError("session not found")
        return fresh

    # -- confirming and executing ---------------------------------------------------------

    async def _confirm(
        self,
        principal: Principal,
        session: SessionSnapshot,
        action: PendingAction,
        confirmation: Confirmation,
        began_at: datetime,
    ) -> TurnReply:
        failures = check_confirmation(
            principal=principal,
            session=session,
            action=action,
            confirmation=confirmation,
            answer_began_at=began_at,
            permitted=await self._permissions.may_execute(
                principal=principal, payload=action.payload
            ),
            violations=await self._rules.violations(principal=principal, payload=action.payload),
        )
        if failures:
            logger.info("confirmation rejected: %s", ",".join(failures))
            return await self._reject(principal, session, action, _first_to_handle(failures))
        # The session write is the gate: a simultaneous second yes loses the
        # compare-and-swap here, before anything is dispatched.
        try:
            session = await self._move(session, S.EXECUTING, confirmed_at=confirmation.confirmed_at)
        except ConcurrentUpdateError:
            session = await self._reload(session)
            if session.state in _HAS_OUTCOME:
                return self._outcome(session)
            return self._reply(session)
        if not await self._close(action, PendingActionStatus.CONSUMED):
            session = await self._move(session, S.FAILED, **_CLEARED)
            return self._outcome(session)
        return await self._dispatch(principal, session, action)

    async def _reject(
        self,
        principal: Principal,
        session: SessionSnapshot,
        action: PendingAction,
        failure: ConfirmationFailure,
    ) -> TurnReply:
        if failure is ConfirmationFailure.WRONG_OWNER:
            raise SessionAccessError("session not found")
        if failure is ConfirmationFailure.EXPIRED:
            if session.state is S.PENDING_SYNC:
                return await self._propose(
                    principal, session, session.drafts, session.not_included, action
                )
            return await self._expire(session, action)
        if failure in {
            ConfirmationFailure.PERMISSION_REVOKED,
            ConfirmationFailure.RULES_FAILED,
        }:
            await self._close(action, PendingActionStatus.CANCELLED)
            session = await self._move(session, S.FAILED, **_CLEARED)
            key = (
                PhraseKey.REFUSE_PERMISSION
                if failure is ConfirmationFailure.PERMISSION_REVOKED
                else PhraseKey.REFUSE_RULES
            )
            return self._outcome(session, self._say(session, key))
        if failure is ConfirmationFailure.READBACK_INCOMPLETE:
            waiting = self._say(session, PhraseKey.CONFIRM_WAIT_FOR_READBACK)
            return self._reply(session, waiting, action=self._view(session, action))
        if failure is ConfirmationFailure.NOT_ACTIVE:
            return self._reply(session, self._say(session, PhraseKey.CONFIRM_UNCLEAR))
        # Stale version or not a clean yes: show the current version again.
        return self._read_back(session, action)

    def _envelope(
        self, principal: Principal, session: SessionSnapshot, action: PendingAction
    ) -> CommandEnvelope:
        assert session.confirmed_at is not None
        return CommandEnvelope(
            idempotency_key=f"{action.action_id}:{action.version}",
            action_id=action.action_id,
            version=action.version,
            principal=principal,
            payload=action.payload,
            payload_hash=action.payload_hash,
            confirmed_at=session.confirmed_at,
        )

    async def _dispatch(
        self, principal: Principal, session: SessionSnapshot, action: PendingAction
    ) -> TurnReply:
        envelope = self._envelope(principal, session, action)
        outcome = await self._attempt(self._executor.execute(envelope))
        return await self._settle(session, outcome)

    async def _attempt(self, call: Awaitable[CommandOutcome | None]) -> CommandOutcome | None:
        """A crash or lost reply says nothing about whether the write happened."""
        try:
            return await call
        except Exception as error:
            logger.warning("command outcome unknown: %s", type(error).__name__)
            return CommandOutcome(status=OutcomeStatus.UNKNOWN, observed_at=self._clock.now())

    async def _settle(self, session: SessionSnapshot, outcome: CommandOutcome | None) -> TurnReply:
        if outcome is None or outcome.status is OutcomeStatus.UNKNOWN:
            return self._outcome(session)  # still EXECUTING
        target = S.COMMITTED if outcome.status is OutcomeStatus.COMMITTED else S.FAILED
        session = await self._move(session, target, **_CLEARED)
        return self._outcome(session)

    async def check_outcome(self, principal: Principal, session_id: str) -> TurnReply:
        """Resolve a lost reply.

        If no command is found, the same confirmed envelope is sent again. It
        carries the same idempotency key, so it can never record twice, even if
        the first attempt was only slow.
        """
        session = await self._load(principal, session_id)
        if session.state is not S.EXECUTING:
            return self._reply(session)
        action = await self._active(session)
        if action is None:
            return self._outcome(session)
        envelope = self._envelope(principal, session, action)
        outcome = await self._attempt(
            self._executor.lookup(org_id=session.org_id, idempotency_key=envelope.idempotency_key)
        )
        if outcome is None:
            return await self._dispatch(principal, session, action)
        return await self._settle(session, outcome)

    # -- offline ------------------------------------------------------------------------------

    async def mark_pending_sync(self, principal: Principal, session_id: str) -> TurnReply:
        """The phone reports that the user confirmed while it had no network."""
        session = await self._load(principal, session_id)
        if session.state is not S.AWAITING_CONFIRMATION:
            return self._reply(session)
        session = await self._move(session, S.PENDING_SYNC)
        return self._outcome(session)

    async def sync(
        self,
        principal: Principal,
        session_id: str,
        *,
        action_id: str,
        version: int,
        payload_hash: str,
    ) -> TurnReply:
        """Send a queued confirmation. All eight checks run again, now.

        A window that closed while offline leads to a new version and a fresh
        read-back, because the phone's own clock is not evidence.
        """
        received_at = self._clock.now()
        session = await self._load(principal, session_id)
        action = await self._active(session)
        if session.state is not S.PENDING_SYNC or action is None:
            return self._reply(session)
        confirmation = Confirmation(
            action_id=action_id,
            version=version,
            payload_hash=payload_hash,
            method=ConfirmationMethod.TAP,
            confirmed_at=received_at,
        )
        if (action_id, version, payload_hash) != (
            action.action_id,
            action.version,
            action.payload_hash,
        ) or action.readback_done_at is None:
            return await self._propose(
                principal, session, session.drafts, session.not_included, action
            )
        return await self._confirm(principal, session, action, confirmation, received_at)


# Everything about the finished or abandoned note is forgotten together.
_CLEARED: Final[dict[str, object]] = {
    "drafts": (),
    "not_included": (),
    "active_action_id": None,
    "confirmed_at": None,
    "pending_clarification": None,
    "clarification_expires_at": None,
    "questions_asked": 0,
    "failed_attempts": 0,
}
