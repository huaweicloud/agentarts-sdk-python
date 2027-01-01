"""OpenAI-compatible Chat Completions route."""

from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http.client import responses
from typing import TYPE_CHECKING, Any
from uuid import uuid4
from weakref import WeakSet

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ._openai_chat import (
    CLIENT_TOOL_PARAMS,
    EFFORTS,
    Completion,
    InvalidParameter,
    check,
    text,
    validate,
)
from .protocols import Context, ProtocolFailure, context, payload, require, resolve, sse

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Collection

    from starlette.types import Receive, Scope, Send

    from .app import AgentArtsRuntimeApp

Row = dict[str, Any]


class OpenAIChatError(Exception):
    """Public adapter error. Use a safe message rather than an upstream exception."""

    def __init__(
        self,
        status: int,
        code: str | None = None,
        message: str | None = None,
        param: str | None = None,
    ) -> None:
        if type(status) is not int or not 400 <= status <= 599:
            raise ValueError("Expected an HTTP error status")
        if code is not None and (
            not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", code)
        ):
            raise ValueError("Invalid public error code")
        if param is not None and (
            not isinstance(param, str) or not re.fullmatch(r"[A-Za-z0-9_.\[\]-]{1,128}", param)
        ):
            raise ValueError("Invalid public error parameter")
        if message is not None and (
            not isinstance(message, str) or not message.strip() or len(message) > 1024
        ):
            raise ValueError("Invalid public error message")
        self.status, self.code, self.message, self.param = status, code, message, param
        super().__init__(message or responses.get(status, "Request failed"))


@dataclass
class OpenAIChatExecution:
    """A chunk stream with optional asynchronous cleanup that retains its execution slot."""

    events: AsyncIterable[Row]
    execution_done: Awaitable[Any] | None = None


async def _identity(
    request: Request, authenticate: Callable[[Request], Any], trusted: bool, signal: asyncio.Event
) -> Context:
    ctx = await asyncio.wait_for(context(request, authenticate, trusted), 5)
    ctx.request_id = "chatcmpl-" + uuid4().hex
    ctx.cancelled = signal
    return ctx


def _error(exc: Exception) -> tuple[int, Row]:
    status = 500
    code = message = param = None
    if isinstance(exc, OpenAIChatError):
        status, code, message, param = exc.status, exc.code, exc.message, exc.param
    elif isinstance(exc, InvalidParameter):
        status, param = 400, exc.field
        if param in CLIENT_TOOL_PARAMS:
            code = "unsupported_parameter"
            message = "Client-side tools are not supported"
        else:
            message = "Invalid parameter: " + param
    elif isinstance(exc, ProtocolFailure) and type(exc.status) is int and 400 <= exc.status <= 599:
        status = exc.status
    elif isinstance(exc, asyncio.TimeoutError):
        status = 408
    kind = {
        401: "authentication_error",
        403: "permission_error",
        408: "timeout_error",
        429: "rate_limit_error",
    }.get(status, "server_error" if status >= 500 else "invalid_request_error")
    message = message or responses.get(status, "Request failed")
    code = code or {
        401: "invalid_api_key",
        403: "permission_denied",
        408: "request_timeout",
        413: "payload_too_large",
        503: "service_unavailable",
        404: "not_found",
        429: "rate_limit_exceeded",
    }.get(status, "internal_error" if status >= 500 else "invalid_request")
    return status, {"error": {"message": message, "type": kind, "param": param, "code": code}}


async def _stream(source: Any, completion: Completion, ctx: Context, send: Send) -> None:
    iterator = aiter(source)
    started = False
    # Hold only the terminal and usage frames until the iterator closes cleanly.
    tail: list[bytes] = []
    try:
        async for row in iterator:
            row = completion.accept(row)
            if not row["choices"] and not completion.include_usage:
                continue
            outgoing = dict(row)
            if not completion.include_usage:
                outgoing.pop("usage", None)
            elif row["choices"]:
                outgoing["usage"] = None
            wire = sse(outgoing).encode()
            if not started:
                headers = Response(
                    media_type="text/event-stream", headers={"cache-control": "no-cache"}
                ).raw_headers
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [h for h in headers if h[0] != b"content-length"],
                    }
                )
                started = True
            if completion.finished:
                tail.append(wire)
            else:
                await send({"type": "http.response.body", "body": wire, "more_body": True})
        completion.end()
        for wire in tail:
            await send({"type": "http.response.body", "body": wire, "more_body": True})
        await send({"type": "http.response.body", "body": b"data: [DONE]\n\n"})
    except Exception as exc:
        if not started:
            raise
        ctx.cancelled.set()
        await send({"type": "http.response.body", "body": sse(_error(exc)[1]).encode()})
    finally:
        close = getattr(iterator, "aclose", None)
        if close is not None:
            await close()


class OpenAIChatRegistration:
    """Registration handle for OpenAI Chat Completions."""

    def __init__(
        self,
        app: AgentArtsRuntimeApp,
        callbacks: Any,
        authenticate: Callable[[Request], Any],
        *,
        trusted: bool,
        max_requests: int,
        bound_model: str | None,
        reasoning_efforts: frozenset[str] | None,
    ) -> None:
        self.app = app
        self.callbacks = callbacks
        self.authenticate = authenticate
        self.trusted = trusted
        self.bound_model = bound_model
        self.reasoning_efforts = reasoning_efforts
        self.closed = False
        self.active: dict[asyncio.Task[None], asyncio.Event] = {}
        self.draining: dict[asyncio.Future[Any], asyncio.Event] = {}
        self.limit = asyncio.Semaphore(max_requests)

    async def dispose(self) -> None:
        self.closed = True
        self.app.routes[:] = [
            r for r in self.app.routes if getattr(r, "endpoint", None) is not self
        ]
        for task, signal in list(self.active.items()):
            signal.set()
            task.cancel()
        await asyncio.gather(*self.active, return_exceptions=True)
        for signal in self.draining.values():
            signal.set()
        await asyncio.gather(*self.draining, return_exceptions=True)
        self.app.state._openai_chat_registrations.discard(self)

    async def _dispatch(self, request: Request, ctx: Context, body: Row, send: Send) -> None:
        async def reply(row: Row) -> None:
            await JSONResponse(row, headers={"cache-control": "no-store"})(
                request.scope, request.receive, send
            )

        body = validate(body)
        check(body.get("model", "agentarts") in ("agentarts", self.bound_model), "model")
        effort = body.get("reasoning_effort")
        if effort is not None and self.reasoning_efforts is not None:
            check(effort in self.reasoning_efforts, "reasoning_effort")
        completion = Completion(body)
        slots = self.app._invocation_semaphore
        require(not slots.locked(), 503)
        await slots.acquire()
        done: asyncio.Future[Any] | None = None
        try:
            source = await resolve(self.callbacks.start_chat(body, ctx))
            if isinstance(source, OpenAIChatExecution):
                if source.execution_done is not None:
                    done = asyncio.ensure_future(source.execution_done)
                source = source.events
            if completion.stream:
                await _stream(source, completion, ctx, send)
            else:
                if not isinstance(source, dict):
                    close = getattr(source, "aclose", None)
                    if close is not None:
                        await close()
                    raise ProtocolFailure(500, "invalid_response")
                await reply(completion.accept(source))
        finally:
            if done is None:
                slots.release()
            else:
                # Keep capacity reserved until both response and adapter teardown finish.
                async def drain(future: asyncio.Future[Any]) -> None:
                    try:
                        await asyncio.gather(future, return_exceptions=True)
                    finally:
                        slots.release()

                cleanup = asyncio.create_task(drain(done))
                self.draining[cleanup] = ctx.cancelled
                cleanup.add_done_callback(lambda task: self.draining.pop(task, None))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        signal = asyncio.Event()
        started = finished = False

        async def checked_send(message: Any) -> None:
            nonlocal started, finished
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                finished = True
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        async def serve() -> None:
            try:
                ctx = await _identity(request, self.authenticate, self.trusted, signal)
                body = await payload(request)
                watcher = asyncio.create_task(disconnect())
                try:
                    await self._dispatch(request, ctx, body, checked_send)
                finally:
                    watcher.cancel()
                    await asyncio.gather(watcher, return_exceptions=True)
            except Exception as exc:
                signal.set()
                if not started:
                    status, row = _error(exc)
                    await JSONResponse(row, status_code=status)(scope, receive, send)

        async def disconnect() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass
            if not finished:
                signal.set()
                task.cancel()

        if self.closed or self.limit.locked():
            status, row = _error(ProtocolFailure(404 if self.closed else 503, "busy"))
            await JSONResponse(row, status_code=status)(scope, receive, send)
            return
        async with self.limit:
            task = asyncio.create_task(serve())
            self.active[task] = signal
            try:
                await task
            except asyncio.CancelledError:
                if not signal.is_set():
                    signal.set()
                    raise
            finally:
                self.active.pop(task, None)


def mount_openai_chat_http(
    app: AgentArtsRuntimeApp,
    callbacks: Any,
    *,
    authenticate: Callable[[Request], Any],
    trusted_gateway: bool = False,
    max_requests: int = 64,
    bound_model: str | None = None,
    reasoning_efforts: Collection[str] | None = None,
) -> OpenAIChatRegistration:
    """Mount OpenAI Chat Completions under the independent /openai/v1 path.

    start_chat(body, ctx) returns a completion dict, an async iterable of chunk
    dicts, or an OpenAIChatExecution that tracks asynchronous cleanup. Enable
    trusted_gateway only behind an authenticated gateway that consumes Authorization.
    The supplied authenticator remains required in both deployment modes.
    """
    if (
        not callable(authenticate)
        or type(trusted_gateway) is not bool
        or type(max_requests) is not int
        or max_requests < 1
    ):
        raise ValueError("Invalid Chat settings")
    if bound_model is not None and not text(bound_model):
        raise ValueError("Invalid bound model")
    if isinstance(reasoning_efforts, str) or (
        reasoning_efforts is not None and any(v not in EFFORTS for v in reasoning_efforts)
    ):
        raise ValueError("Invalid reasoning efforts")
    if not callable(getattr(callbacks, "start_chat", None)):
        raise ValueError("Missing start_chat")
    path = "/openai/v1/chat/completions"
    if any(getattr(route, "path", None) == path for route in app.routes):
        raise ValueError("OpenAI Chat is already mounted")
    registration = OpenAIChatRegistration(
        app,
        callbacks,
        authenticate,
        trusted=trusted_gateway,
        max_requests=max_requests,
        bound_model=bound_model,
        reasoning_efforts=None if reasoning_efforts is None else frozenset(reasoning_efforts),
    )
    app.add_route(path, registration, methods=["POST"])
    if not hasattr(app.state, "_openai_chat_registrations"):
        registrations: WeakSet[OpenAIChatRegistration] = WeakSet()
        app.state._openai_chat_registrations = registrations
        lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def managed(application: AgentArtsRuntimeApp) -> AsyncIterator[Any]:
            async with lifespan(application) as state:
                try:
                    yield state
                finally:
                    await asyncio.gather(*(item.dispose() for item in list(registrations)))

        app.router.lifespan_context = managed
    app.state._openai_chat_registrations.add(registration)
    return registration
