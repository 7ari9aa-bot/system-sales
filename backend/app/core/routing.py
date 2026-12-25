"""Routing that keeps a write durable before the client is told it happened.

FastAPI runs the exit code of a ``yield`` dependency AFTER the response has been sent, so
``get_db``'s ``async with session.begin(): yield session`` used to COMMIT after the client
already held its 201. Anything that reads the row it just created, in a second request, could
arrive inside that window and get a 404 for something that plainly exists a moment later. The
live POS flow does exactly that — create the profile, then create the register on it — and it
was the intermittent ``pos profile <id> not found`` in the browser suite: two requests 22 ms
apart, one 201 and one 404, against a database that had the row the whole time.
"""

from __future__ import annotations

import logging
import re

from fastapi import Request, Response
from fastapi.routing import APIRoute
from starlette.responses import StreamingResponse

logger = logging.getLogger(__name__)


class CommitBeforeResponseRoute(APIRoute):
    """Commit the request's transaction before the response body leaves the process.

    ``get_db`` publishes its session on ``request.state.db_session``; this route handler closes
    the transaction here, while the response object is still in our hands. The dependency's own
    exit then finds no open transaction and does nothing, so nothing commits twice.

    An endpoint that raises never reaches this code: the exception propagates, the dependency's
    exit rolls back, and a failed request writes nothing — the same guarantee as before.
    """

    def get_route_handler(self):  # type: ignore[no-untyped-def]
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            response = await original(request)
            if isinstance(response, StreamingResponse):
                # A stream (SSE) keeps reading through the session while it runs; committing here
                # would close the transaction under it and the next read would open a fresh one
                # with no tenant GUC bound — RLS would hide every row. Streams keep the old
                # ordering: they answer first, commit at exit.
                return response
            session = getattr(request.state, "db_session", None)
            if session is not None and session.in_transaction():
                await session.commit()
            return response

        return handler


#: Set on ``session.info`` the first time a request flushes a write.
#:
#: The identity-map heuristic below cannot see a write that was flushed inside a SAVEPOINT:
#: ``session.begin_nested()`` + ``flush()`` moves the object out of ``session.new``, so a
#: catalog write looked read-only and the middleware skipped the early commit. The live POS
#: suite caught it — ``POST /products``, ``POST /products/{id}/variants`` and then
#: ``POST /variants/{id}/identifiers`` 22 ms later answered "variant <id> not found" for a
#: row the API had just created, and only a retry (after the dependency's late commit) worked.
WRITE_FLUSHED = "wrote"


def _mark_write(session: object, flush_context: object, instances: object = None) -> None:
    """SQLAlchemy ``after_flush`` listener: this session wrote, whatever the identity map says."""
    info = getattr(session, "info", None)
    if info is not None:
        info[WRITE_FLUSHED] = True


#: DML verbs in a raw statement. ``after_flush`` only fires for ORM flushes:
#: a ``text("INSERT ...")``, a core insert, a sequence-counter UPDATE or a
#: raw audit/outbox write leaves the identity map empty and set no marker,
#: so the middleware judged the request read-only and the commit fell back
#: to the dependency exit — after the client was already told the write
#: happened (the live-api cashier-expense / activity-log flake class: the
#: next read could not see the row the API had just answered for).
_RAW_WRITE = re.compile(
    r"\b(insert\s+(into\s+)?[\w\".]+|update\s+[\w\".]+\s+set"
    r"|delete\s+(from\s+)?[\w\".]+|merge\s+into)\b",
    re.I,
)


def _mark_raw_write(state: object) -> None:
    """SQLAlchemy ``do_orm_execute`` listener: raw/core DML is a write too."""
    statement = getattr(state, "statement", None)
    session = getattr(state, "session", None)
    info = getattr(session, "info", None)
    if statement is None or info is None or info.get(WRITE_FLUSHED):
        return
    if (
        getattr(statement, "is_insert", False)
        or getattr(statement, "is_update", False)
        or getattr(statement, "is_delete", False)
    ):
        info[WRITE_FLUSHED] = True
        return
    text = getattr(statement, "text", None)
    if isinstance(text, str) and _RAW_WRITE.search(text):
        info[WRITE_FLUSHED] = True


def _has_pending_writes(session: object) -> bool:
    """Does this session hold changes that are not in the database yet?

    Read-only work never needs the early commit, and for a stream it is actively wrong: the
    endpoint keeps reading through the same session while it sends, so closing the transaction
    under it would drop the tenant GUC and RLS would hide every row from the next read.
    """
    info = getattr(session, "info", None)
    if info is not None and info.get(WRITE_FLUSHED):
        return True
    new = getattr(session, "new", None)
    dirty = getattr(session, "dirty", None)
    deleted = getattr(session, "deleted", None)
    if new is None or dirty is None or deleted is None:
        return False
    return bool(new or dirty or deleted)


class CommitBeforeResponseMiddleware:
    """The same guarantee as ``CommitBeforeResponseRoute``, for every route the app serves.

    The route class is set on the ``/api/v1`` router, but FastAPI builds a module router's routes
    with THAT router's class: ``include_router`` keeps the included ``APIRoute`` objects, so the
    parent's ``route_class`` never reached a single endpoint. The guarantee was inert — which is
    why the browser suite kept meeting "product <id> not found" and "register <id> not found"
    on rows the API had answered 201 for a few milliseconds earlier.

    This middleware closes the window where it actually exists: at ``http.response.start``, after
    the endpoint returned and before the first byte leaves the process, while ``get_db``'s
    transaction is still open. It commits only when the session holds pending writes, so a
    read-only request — and a streaming one — is untouched.
    """

    def __init__(self, app: object) -> None:  # type: ignore[no-untyped-def]
        self.app = app

    async def __call__(self, scope, receive, send):  # type: ignore[no-untyped-def]
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        commit_failed = False

        async def send_committing_first(message):  # type: ignore[no-untyped-def]
            nonlocal commit_failed
            if commit_failed:
                # The original response is swallowed whole: the client gets
                # the 500 sent below, never the success it did not earn.
                return
            if message["type"] == "http.response.start":
                if not await _commit_pending_writes(scope, message):
                    commit_failed = True
                    body = b'{"detail": "the write could not be committed; nothing was saved"}'
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 500,
                            "headers": [
                                (b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode()),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": body})
                    return
            await send(message)

        await self.app(scope, receive, send_committing_first)


def _is_stream(message: object) -> bool:
    """Is this response an event stream? Read from the headers the app is about to send."""
    headers = getattr(message, "get", lambda *_: None)("headers") or ()
    for name, value in headers:
        if name.lower() == b"content-type" and value.lower().startswith(b"text/event-stream"):
            return True
    return False


async def _commit_pending_writes(scope, message=None) -> bool:  # type: ignore[no-untyped-def]
    """Commit before the response starts. False ONLY when a needed commit failed."""
    if message is not None and _is_stream(message):
        # A stream keeps reading through the same session while it sends; the commit belongs at
        # the dependency's exit, not here.
        return True
    status = (message or {}).get("status") or 200
    if status >= 400:
        # A handled error may carry partial writes the dependency exit rolls
        # back; early-committing it would persist a refused request's
        # half-work. The error response itself needs no durability promise.
        return True
    state = scope.get("state") or {}
    session = state.get("db_session")
    if session is None:
        return True
    in_transaction = getattr(session, "in_transaction", None)
    if not (callable(in_transaction) and in_transaction()):
        return True
    if not _has_pending_writes(session):
        return True
    try:
        await session.commit()
    except Exception:
        # Fail closed: the client must not be told a write succeeded when it
        # is not durable. The middleware replaces the response with a 500;
        # the dependency exit then rolls the transaction back.
        logger.exception("commit-before-response failed")
        return False
    return True
