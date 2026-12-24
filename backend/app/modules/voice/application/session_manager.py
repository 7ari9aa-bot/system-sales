"""One live voice session, from the moment a principal is proved to the moment it is closed.

The manager is the control plane: it decides who the session belongs to, which persona it runs,
which capability it holds and which state it is in. It never touches audio. That separation is
what lets the media plane scale on its own, and it is why every permission question is answered
here, once, at the start of the session and again on every tool call.

Two rules are enforced here rather than trusted from a caller:

* the tenant is fixed when the session is created (invariant 8) — a request that names another
  tenant is refused, never re-scoped;
* a session id handed twice for the same client key returns the session already open instead of
  opening a second one, so a retried "start" from a flaky phone cannot bill two sessions.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, replace
from typing import Protocol

from app.core.errors import ConflictError, NotFoundError
from app.modules.voice.application.limits import (
    MAX_CALL_DURATION,
    MAX_DURATION_REASON,
    call_too_long,
)
from app.modules.voice.domain.personas import PersonaType, PrincipalType
from app.modules.voice.domain.states import (
    IllegalTransition,
    VoiceSessionState,
    agent_may_speak,
    next_session_state,
    session_is_terminal,
)
from app.modules.voice.security.capabilities import (
    AuthenticationLevel,
    ChannelType,
    SessionCapability,
    ToolGateway,
    assert_same_tenant,
    resolve_capability,
)

#: How long a session may sit without a socket ever attaching. A call is opened by POST /sessions
#: and only becomes live when the browser's audio socket connects; a tab that was closed, a
#: refused microphone or a provider that was down left the row in CONFIGURING with the default
#: one-hour capability, so three abandoned attempts counted as three live calls and the shop's
#: call ceiling refused every new call with a 429 for the next hour (measured on production: live=3
#: from three sessions that never carried audio). The ticket that opens the socket lives 60 s, so
#: two minutes is longer than any real connect and shorter than anyone's patience.
CONFIGURING_LEASE = dt.timedelta(minutes=2)

#: How long a live call may go without proving it is still there. Every (re)connect and every
#: stretch of audio extends it, so only a call whose media really vanished ever runs out.
LIVE_LEASE = dt.timedelta(hours=1)

_LIVE_STATES = frozenset(
    {
        VoiceSessionState.CREATED,
        VoiceSessionState.AUTHENTICATING,
        VoiceSessionState.CONFIGURING,
        VoiceSessionState.CONNECTING,
        VoiceSessionState.ACTIVE,
        VoiceSessionState.DEGRADED,
        VoiceSessionState.INTERRUPTED,
        VoiceSessionState.HANDOFF_PENDING,
        VoiceSessionState.HUMAN_ACTIVE,
        VoiceSessionState.CLOSING,
    }
)


@dataclass(frozen=True, slots=True)
class VoiceSessionRecord:
    """The durable shape of a session. Everything an operator needs to explain it later."""

    session_id: uuid.UUID
    tenant_id: uuid.UUID
    workspace_id: uuid.UUID | None
    capability: SessionCapability
    state: VoiceSessionState
    trace_id: str
    client_key: str | None = None
    provider_session_id: str | None = None
    provider_name: str | None = None
    created_at: dt.datetime = dt.datetime.min.replace(tzinfo=dt.UTC)
    updated_at: dt.datetime = dt.datetime.min.replace(tzinfo=dt.UTC)
    last_completed_turn: int = 0
    closed_reason: str | None = None

    @property
    def persona(self) -> PersonaType:
        return self.capability.persona

    @property
    def may_speak(self) -> bool:
        return agent_may_speak(self.state)


class SessionStore(Protocol):
    """Where records live. In-memory for tests, Postgres in the service."""

    async def get(self, session_id: uuid.UUID) -> VoiceSessionRecord | None: ...

    async def put(self, record: VoiceSessionRecord) -> None: ...

    async def compare_and_save(
        self, record: VoiceSessionRecord, expected: frozenset[VoiceSessionState]
    ) -> bool:
        """Save only if the row is still in one of ``expected``; say whether it was."""
        ...

    async def find_by_client_key(
        self, tenant_id: uuid.UUID, client_key: str
    ) -> VoiceSessionRecord | None: ...

    async def count_live(self, tenant_id: uuid.UUID, *, now: dt.datetime | None = None) -> int:
        """How many calls this shop has open right now, in the caller's own scope.

        ``now`` is the manager's clock: a lease that has run out is not a live call, and the
        ceiling must not be spent on sessions whose socket never came.
        """
        ...


class InMemorySessionStore:
    """The store tests use, and the reference for the SQL one that follows it."""

    def __init__(self) -> None:
        self._records: dict[uuid.UUID, VoiceSessionRecord] = {}

    async def get(self, session_id: uuid.UUID) -> VoiceSessionRecord | None:
        return self._records.get(session_id)

    async def compare_and_save(
        self, record: VoiceSessionRecord, expected: frozenset[VoiceSessionState]
    ) -> bool:
        """The reference implementation of the conditional write the SQL store performs.

        There is no await between the check and the assignment, so the pair is atomic here in a
        way that a read-then-write in the caller never is: two closes that overlap produce one
        winner in memory exactly like they do against Postgres.
        """
        current = self._records.get(record.session_id)
        if current is None or current.state not in expected:
            return False
        self._records[record.session_id] = record
        return True

    async def put(self, record: VoiceSessionRecord) -> None:
        self._records[record.session_id] = record

    async def find_by_client_key(
        self, tenant_id: uuid.UUID, client_key: str
    ) -> VoiceSessionRecord | None:
        for record in self._records.values():
            if record.tenant_id == tenant_id and record.client_key == client_key:
                return record
        return None

    async def count_live(self, tenant_id: uuid.UUID, *, now: dt.datetime | None = None) -> int:
        moment = now or dt.datetime.now(dt.UTC)
        return sum(
            1
            for record in self._records.values()
            if record.tenant_id == tenant_id
            and record.state in _LIVE_STATES
            and (record.capability.expires_at is None or record.capability.expires_at > moment)
        )


#: States in which the agent has not spoken yet, so "interrupt" has nothing to stop.
_PRE_LIVE_STATES = frozenset(
    {
        VoiceSessionState.CREATED,
        VoiceSessionState.AUTHENTICATING,
        VoiceSessionState.CONFIGURING,
        VoiceSessionState.CONNECTING,
    }
)


class VoiceSessionManager:
    """Creates sessions, moves them through the state machine, and refuses anything else."""

    def __init__(
        self,
        store: SessionStore,
        *,
        gateway: ToolGateway | None = None,
        clock: callable[[], dt.datetime] | None = None,
    ) -> None:
        self._store = store
        self._gateway = gateway or ToolGateway()
        self._clock = clock or (lambda: dt.datetime.now(dt.UTC))

    async def start(
        self,
        *,
        principal_type: PrincipalType,
        principal_id: uuid.UUID | None,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        held_scopes: frozenset[str] = frozenset(),
        channel: ChannelType = ChannelType.WEB_VOICE,
        client_key: str | None = None,
        authentication_level: AuthenticationLevel = AuthenticationLevel.ANONYMOUS,
        agent_version_id: uuid.UUID | None = None,
        trace_id: str | None = None,
    ) -> VoiceSessionRecord:
        if client_key is not None:
            existing = await self._store.find_by_client_key(tenant_id, client_key)
            if existing is not None and existing.state in _LIVE_STATES:
                return existing

        capability = resolve_capability(
            principal_type=principal_type,
            principal_id=principal_id,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            held_scopes=held_scopes,
            channel=channel,
            authentication_level=authentication_level,
            agent_version_id=agent_version_id,
            issued_at=self._clock(),
            # Until a socket attaches, the lease is short: an unconnected session must stop
            # counting against the shop's call ceiling instead of blocking it for an hour.
            ttl_seconds=int(CONFIGURING_LEASE.total_seconds()),
        )
        now = self._clock()
        record = VoiceSessionRecord(
            session_id=capability.session_id,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            capability=capability,
            state=VoiceSessionState.CREATED,
            trace_id=trace_id or f"voice-{capability.session_id}",
            client_key=client_key,
            created_at=now,
            updated_at=now,
        )
        record = await self._move(record, VoiceSessionState.AUTHENTICATING)
        record = await self._move(record, VoiceSessionState.CONFIGURING)
        return record

    async def live_count(self, tenant_id: uuid.UUID) -> int:
        """How many calls this shop has open, for the ceiling on simultaneous calls."""
        return await self._store.count_live(tenant_id, now=self._clock())

    async def find_open(
        self, tenant_id: uuid.UUID, client_key: str | None
    ) -> VoiceSessionRecord | None:
        """The live session this browser key already owns, if any.

        ``start`` answers the same question to decide whether to reuse a session; the API asks it
        too, because a replayed key is a resumed call and a fresh one is a started call, and the
        rest of the platform is told which.
        """
        if client_key is None:
            return None
        existing = await self._store.find_by_client_key(tenant_id, client_key)
        return existing if existing is not None and existing.state in _LIVE_STATES else None

    async def attach_provider(
        self, session_id: uuid.UUID, provider_session_id: str
    ) -> VoiceSessionRecord:
        record = await self.require(session_id)
        record = await self._move(
            replace(record, provider_session_id=provider_session_id),
            VoiceSessionState.CONNECTING,
        )
        return record

    async def rebind_provider(
        self, session_id: uuid.UUID, provider_session_id: str
    ) -> VoiceSessionRecord:
        """Point a live session at a new provider session after a media drop.

        No state move: the session was already past CONNECTING, and pretending it connects again
        would be a lie about what the caller experienced. Recovery degrades, rebinds, reactivates.
        """
        record = await self.require(session_id)
        return await self._save(replace(record, provider_session_id=provider_session_id))

    async def activate(self, session_id: uuid.UUID) -> VoiceSessionRecord:
        return await self._move(await self.require(session_id), VoiceSessionState.ACTIVE)

    async def activate_live(
        self,
        session_id: uuid.UUID,
        provider_session_id: str,
        *,
        tenant_id: uuid.UUID | None = None,
    ) -> VoiceSessionRecord:
        """Attach the provider session a socket just opened and mark the call live.

        This is the move the socket path never made: a session opened by
        POST /sessions sits in CONFIGURING, and without attach+activate the
        setup reaper closes a call that is carrying audio (``setup_timeout``)
        while the duration cap, which keys off a live call, never gets its
        chance. A reconnect of an already-live call rebinds to the new
        provider session instead of pretending it connects again; a handoff
        in progress keeps its state, because the human still owns the call.
        A terminal session is refused, never resurrected.
        """
        record = await self._authorized(session_id, tenant_id)
        if session_is_terminal(record.state):
            raise ConflictError(f"voice session is already {record.state.value}")
        if record.state in (
            VoiceSessionState.CREATED,
            VoiceSessionState.AUTHENTICATING,
            VoiceSessionState.CONFIGURING,
        ):
            # Walk the machine honestly to CONFIGURING first (start() leaves
            # it there; an older row may not have got that far).
            while record.state is not VoiceSessionState.CONFIGURING:
                record = await self._move(
                    record,
                    VoiceSessionState.AUTHENTICATING
                    if record.state is VoiceSessionState.CREATED
                    else VoiceSessionState.CONFIGURING,
                )
            await self.attach_provider(session_id, provider_session_id)
            return await self.activate(session_id)
        if record.state is VoiceSessionState.CONNECTING:
            await self.rebind_provider(session_id, provider_session_id)
            return await self.activate(session_id)
        if record.state in (VoiceSessionState.DEGRADED, VoiceSessionState.INTERRUPTED):
            await self.rebind_provider(session_id, provider_session_id)
            return await self.resume(session_id)
        if record.state in (
            VoiceSessionState.ACTIVE,
            VoiceSessionState.HANDOFF_PENDING,
            VoiceSessionState.HUMAN_ACTIVE,
        ):
            return await self.rebind_provider(session_id, provider_session_id)
        raise ConflictError(f"voice session cannot go live from {record.state.value}")

    async def degrade(self, session_id: uuid.UUID) -> VoiceSessionRecord:
        return await self._move(await self.require(session_id), VoiceSessionState.DEGRADED)

    async def interrupt(
        self, session_id: uuid.UUID, *, tenant_id: uuid.UUID | None = None
    ) -> VoiceSessionRecord:
        """Stop the agent mid-sentence, when there is a sentence to stop.

        Before the call is live nothing is being spoken, so an interrupt is a no-op that returns
        the session as it stands rather than an illegal move. A browser sends it from a button
        that does not know the state machine, and a 500 for pressing stop too early is a bug the
        caller experiences as a broken call.
        """
        record = await self._authorized(session_id, tenant_id)
        if record.state in _PRE_LIVE_STATES:
            return record
        return await self._move(record, VoiceSessionState.INTERRUPTED)

    async def resume(self, session_id: uuid.UUID) -> VoiceSessionRecord:
        return await self._move(await self.require(session_id), VoiceSessionState.ACTIVE)

    async def begin_handoff(
        self, session_id: uuid.UUID, *, tenant_id: uuid.UUID | None = None
    ) -> VoiceSessionRecord:
        record = await self._authorized(session_id, tenant_id)
        return await self._move(record, VoiceSessionState.HANDOFF_PENDING)

    async def human_takeover(self, session_id: uuid.UUID) -> VoiceSessionRecord:
        """The staff member owns the call now; the agent is silent until it is closed."""
        return await self._move(await self.require(session_id), VoiceSessionState.HUMAN_ACTIVE)

    async def close(
        self,
        session_id: uuid.UUID,
        *,
        reason: str = "caller_hangup",
        tenant_id: uuid.UUID | None = None,
    ) -> VoiceSessionRecord:
        record, _ = await self.close_if_live(session_id, reason=reason, tenant_id=tenant_id)
        return record

    async def close_if_live(
        self,
        session_id: uuid.UUID,
        *,
        reason: str = "caller_hangup",
        tenant_id: uuid.UUID | None = None,
    ) -> tuple[VoiceSessionRecord, bool]:
        """Close the call once, and say whether this call was the one that closed it.

        Reading the row and then saving it twice is not a close, it is a suggestion: a tab that
        dies and a finger on the hang-up button arrive at the same instant, both read ACTIVE,
        both write CLOSED, and the shop learns that one call ended twice. The row lock makes the
        pair serialise, and the second one returns the state the first one left behind with
        ``changed`` false, so the caller can skip the announcement it would otherwise repeat.
        """
        record = await self._authorized(session_id, tenant_id)
        if session_is_terminal(record.state):
            return record, False
        try:
            closing = next_session_state(record.state, VoiceSessionState.CLOSING)
            closed = next_session_state(closing, VoiceSessionState.CLOSED)
        except IllegalTransition as exc:
            raise ConflictError(
                f"voice session cannot move from {record.state.value} to "
                f"{VoiceSessionState.CLOSED.value}"
            ) from exc
        candidate = replace(
            record,
            state=closed,
            closed_reason=reason,
            updated_at=self._clock(),
        )
        won = await self._store.compare_and_save(candidate, frozenset({record.state}))
        if not won:
            # Somebody else closed it between the read and the write. Their reason is the one
            # that happened; this close reports it and announces nothing.
            return await self.require(session_id), False
        return candidate, True

    async def fail(self, session_id: uuid.UUID, *, reason: str) -> VoiceSessionRecord:
        record = await self.require(session_id)
        record = await self._move(record, VoiceSessionState.FAILED)
        return await self._save(replace(record, closed_reason=reason))

    async def renew(self, session_id: uuid.UUID) -> VoiceSessionRecord | None:
        """Extend the lease of a call that is demonstrably still alive.

        A session row carries the capability's expiry, which is also what a tab that dies leaves
        behind: nothing else would ever tell the sweeper that this call is over. Extending it on
        every (re)connect and while audio flows means the expiry only passes when the media is
        really gone, so the sweeper closes lost calls instead of long ones.
        """
        record = await self._store.get(session_id)
        if record is None or session_is_terminal(record.state):
            return None
        now = self._clock()
        # A lease is never extended past the moment the call must end, so the cap cannot be
        # outrun by the very heartbeat that keeps a forgotten tab alive.
        expires_at = min(now + LIVE_LEASE, record.created_at + MAX_CALL_DURATION)
        return await self._save(
            replace(record, capability=replace(record.capability, expires_at=expires_at))
        )

    async def close_if_too_long(self, session_id: uuid.UUID) -> VoiceSessionRecord | None:
        """End a call that has been open longer than a call may be.

        Returns the closed record when this call closed it, and None when the call is already over
        or still within its cap, so the caller can announce an ending only once.
        """
        record = await self._store.get(session_id)
        if record is None or session_is_terminal(record.state):
            return None
        if not call_too_long(record.created_at, self._clock()):
            return None
        return await self.close(session_id, reason=MAX_DURATION_REASON)

    async def note_turn_completed(self, session_id: uuid.UUID, sequence: int) -> VoiceSessionRecord:
        record = await self.require(session_id)
        return await self._save(
            replace(record, last_completed_turn=max(record.last_completed_turn, sequence))
        )

    async def _authorized(
        self, session_id: uuid.UUID, tenant_id: uuid.UUID | None
    ) -> VoiceSessionRecord:
        """A session reached from a request that names a tenant is checked against it.

        The SQL store leans on RLS, but the API must not: a by-id read that answers 200 for a
        foreign id teaches the caller the session exists, and an in-memory store would hand it
        over. Every router path goes through here.
        """
        record = await self.require(session_id)
        if tenant_id is not None:
            assert_same_tenant(record.capability, tenant_id)
        return record

    async def require(self, session_id: uuid.UUID) -> VoiceSessionRecord:
        record = await self._store.get(session_id)
        if record is None:
            raise NotFoundError("voice session not found")
        return record

    async def for_tenant(self, session_id: uuid.UUID, tenant_id: uuid.UUID) -> VoiceSessionRecord:
        """The only way to reach a session by id from a request that names a tenant."""
        record = await self.require(session_id)
        assert_same_tenant(record.capability, tenant_id)
        return record

    async def _move(
        self, record: VoiceSessionRecord, target: VoiceSessionState
    ) -> VoiceSessionRecord:
        if session_is_terminal(record.state):
            raise ConflictError(f"voice session is already {record.state.value}")
        try:
            state = next_session_state(record.state, target)
        except IllegalTransition as exc:
            # The machine refuses the move with a plain exception, and nothing between here and
            # the route catches it: pressing stop during a human takeover answered 500, which a
            # caller reads as "the call is broken" rather than "that move is not allowed". The
            # refusal is the machine's rule, so it is reported as a conflict, not swallowed.
            raise ConflictError(
                f"voice session cannot move from {record.state.value} to {target.value}"
            ) from exc
        return await self._save(replace(record, state=state))

    async def _save(self, record: VoiceSessionRecord) -> VoiceSessionRecord:
        record = replace(record, updated_at=self._clock())
        await self._store.put(record)
        return record
