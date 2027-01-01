"""AgentArts AG-UI execution, cursor-based reconnect and stop."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4
from weakref import WeakSet, WeakValueDictionary

import anyio
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from agentarts.sdk.utils.agui_input import AguiInputError, attach_sequence
from agentarts.sdk.utils.protocol_wire import check_input

from ._agui_session import AgentContext, AguiExecutionError, Event, public_failure
from ._agui_store import ThreadStore
from ._agui_wire import encode, identifier
from .model import SESSION_HEADER, USER_ID_HEADER
from .protocols import Context, ProtocolFailure, context, require, resolve, sse

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Sequence

    from starlette.types import Receive, Scope, Send

    from .app import AgentArtsRuntimeApp

__all__ = [
    "AgentContext",
    "AguiAgent",
    "AguiExecutionError",
    "ThreadStore",
    "create_agui_agent",
    "create_agui_adapter",
    "mount_agui_agent",
]

log = logging.getLogger(__name__)
_FAILURE = {"type": "RUN_ERROR", "code": "EXECUTION_FAILED", "message": "Agent execution failed"}
_STREAM = {"cache-control": "no-cache", "x-accel-buffering": "no"}
_owners: WeakValueDictionary[str, _Run] = WeakValueDictionary()


def _digest(value: Any) -> str:
    # Preserve namespace keys written by earlier Python releases.
    raw = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _resume(body: Event, pending: list[Event]) -> None:
    answers = {}
    for index, entry in enumerate(body.get("resume", [])):
        if entry["interruptId"] in answers:
            msg = "Duplicate resume entries"
            raise AguiInputError(
                [{"path": ["resume", index], "code": "duplicate_interrupt", "message": msg}],
                "INVALID_RESUME",
                msg,
            )
        answers[entry["interruptId"]] = entry
    required = {item["id"] for item in pending}
    require(answers.keys() <= required, 400, "INVALID_RESUME")
    for item in pending:
        answer = answers.get(item["id"])
        path = ["resume", item["id"][:64]]
        if not answer:
            msg = "Every pending interrupt needs an explicit answer"
            raise AguiInputError(
                [{"path": path, "code": "missing_interrupt", "message": msg}],
                "INCOMPLETE_RESUME",
                msg,
            )
        if item.get("expiresAt") and answer["status"] == "resolved":
            try:
                expiry = datetime.fromisoformat(item["expiresAt"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if expiry.timestamp() <= time.time():
                msg = "Expired interrupt must be cancelled"
                raise AguiInputError(
                    [{"path": path, "code": "expired_interrupt", "message": msg}],
                    "EXPIRED_INTERRUPT",
                    msg,
                )
    body["resume"] = list(answers.values())


def _parse(raw: bytearray) -> Any:
    value = json.loads(raw.decode("utf-8-sig"))
    todo = [(value, 0)]
    nodes = 0
    while todo:
        item, depth = todo.pop()
        nodes += 1
        require(depth <= 64 and nodes <= 20000, 400, "INVALID_JSON")
        if isinstance(item, dict):
            require(
                not {"__proto__", "constructor", "prototype"}.intersection(item),
                400,
                "INVALID_JSON",
            )
            todo.extend((v, depth + 1) for v in item.values())
        elif isinstance(item, list):
            todo.extend((v, depth + 1) for v in item)
        elif isinstance(item, float):
            require(math.isfinite(item), 400, "INVALID_JSON")
    encode(value)
    return value


async def _body(request: Request, limit: int, timeout: float) -> Any:
    require(
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        == "application/json",
        415,
        "UNSUPPORTED_MEDIA_TYPE",
    )

    async def read() -> bytearray:
        buf = bytearray()
        async for part in request.stream():
            require(len(buf) + len(part) <= limit, 413, "PAYLOAD_TOO_LARGE")
            buf.extend(part)
        return buf

    try:
        return _parse(await asyncio.wait_for(read(), timeout))
    except asyncio.TimeoutError:
        raise ProtocolFailure(408, "BODY_TIMEOUT") from None
    except ClientDisconnect:
        raise ProtocolFailure(408, "REQUEST_ABORTED") from None
    except (ValueError, RecursionError):
        raise ProtocolFailure(400, "INVALID_JSON") from None


def _origins(values: Sequence[str]) -> set[str]:
    if not isinstance(values, (list, tuple)) or len(values) > 32:
        msg = "Invalid CORS origins"
        raise ValueError(msg)
    origins = set()
    for value in values:
        url = urlsplit(value)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or "*" in value
            or url.query
            or url.fragment
            or url.path not in ("", "/")
            or re.search(r"[\s\x00-\x1f\x7f]", value)
        ):
            msg = "Invalid CORS origin"
            raise ValueError(msg)
        host = url.hostname.encode("idna").decode()
        if ":" in host:
            host = f"[{host}]"
        if url.port is not None and url.port != (443 if url.scheme == "https" else 80):
            host += f":{url.port}"
        origins.add(f"{url.scheme}://{host}")
    return origins


def _error(status: int, code: str) -> JSONResponse:
    if code == "CAPACITY":
        status, code = 429, "RUNTIME_CAPACITY_EXCEEDED"
    message = (
        "X-Hw-Agentarts-Session-Id must equal RunAgentInput.threadId."
        if code == "SESSION_ID_MISMATCH"
        else code.replace("_", " ").capitalize()
    )
    return JSONResponse({"error": {"code": code, "message": message}}, status)


class _Run:
    """A single viewer may attach to the retained suffix while execution remains active."""

    def __init__(self, ctx: Context, current: Event, limit: int) -> None:
        self.ctx, self.current = ctx, current
        self.attached = False
        self.limit = max(limit, 512 * 1024)
        self.token = str(uuid4())
        self.journal: deque[tuple[str, int]] = deque()
        self.offset = self.size = 0
        self.changed = asyncio.Event()
        self.done = asyncio.Event()
        self.task: asyncio.Task[None] | None = None
        self.worker: asyncio.Task[Any] | None = None

    def cancel(self) -> None:
        if not self.ctx.cancelled.is_set():
            self.ctx.cancelled.set()
            if self.worker and not self.worker.done():
                # Give a cooperative handler waiting on cancelled a chance to return usage.
                asyncio.get_running_loop().call_later(0.1, self.worker.cancel)

    def publish(self, event: Event) -> None:
        frame = sse(event, ident=str(self.offset + len(self.journal)))
        length = len(encode(event))
        self.journal.append((frame, length))
        self.size += length
        while len(self.journal) > 1 and (len(self.journal) > 8192 or self.size > self.limit):
            self.size -= self.journal.popleft()[1]
            self.offset += 1
        self.changed.set()

    async def frames(self, cursor: int) -> AsyncIterator[str]:
        while True:
            if cursor < self.offset:
                yield sse(
                    {
                        "type": "RUN_ERROR",
                        "message": "Event history unavailable",
                        "code": "HISTORY_LOST",
                    },
                    ident=str(cursor),
                )
                return
            if cursor - self.offset < len(self.journal):
                yield self.journal[cursor - self.offset][0]
                cursor += 1
            elif self.done.is_set():
                return
            else:
                self.changed.clear()
                await self.changed.wait()

    def response(self, cursor: int = 0) -> Response:
        require(not self.attached, 409, "RUN_ALREADY_ATTACHED")
        require(self.offset <= cursor <= self.offset + len(self.journal), 400, "INVALID_ATTACH")
        self.attached = True
        run = self

        class Observer(StreamingResponse):
            async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
                try:
                    # ASGI 2.4 can otherwise delay disconnect detection until the next send.
                    async with anyio.create_task_group() as group:

                        async def observe() -> None:
                            await self.listen_for_disconnect(receive)
                            group.cancel_scope.cancel()

                        group.start_soon(observe)
                        try:
                            await self.stream_response(send)
                        except OSError:
                            pass
                        finally:
                            group.cancel_scope.cancel()
                finally:
                    run.attached = False

        return Observer(self.frames(cursor), media_type="text/event-stream", headers=_STREAM)


class AguiAgent:
    """AG-UI ASGI protocol registration. Call await agent.unmount() for independent removal."""

    _methods = ("POST", "POST")

    def __init__(
        self,
        app: AgentArtsRuntimeApp,
        *,
        authenticate: Callable[[Request], Any],
        execute: Callable[[Event, AgentContext], Any],
        storage: ThreadStore | None = None,
        trusted_gateway: bool = False,
        namespace: str | None = None,
        path: str = "/ag-ui/agent",
        execution_timeout: float = 120,
        max_output_bytes: int = 16 * 1024**2,
        resolve_session_scope: Callable[[Request, tuple[str, str]], Any] | None = None,
        allowed_origins: Sequence[str] = (),
        extra_allowed_headers: Sequence[str] = (),
        max_requests: int | None = None,
        max_body_bytes: int = 96 * 1024**2,
        body_timeout: float = 10,
    ) -> None:
        if (
            type(trusted_gateway) is not bool
            or not callable(authenticate)
            or not callable(execute)
            or (resolve_session_scope is not None and not callable(resolve_session_scope))
        ):
            msg = "Invalid AG-UI callback"
            raise TypeError(msg)
        if (
            any(
                type(v) is not int or not 0 < v <= 96 * 1024**2
                for v in (max_body_bytes, max_output_bytes)
            )
            or any(
                type(v) not in (int, float) or not 0 < v <= 2147483.647
                for v in (body_timeout, execution_timeout)
            )
            or (
                max_requests is not None
                and (type(max_requests) is not int or not 1 <= max_requests <= 9007199254740991)
            )
        ):
            msg = "Invalid AG-UI limit"
            raise ValueError(msg)
        self.origins = _origins(allowed_origins)
        self.headers = [
            "authorization",
            "content-type",
            "x-api-key",
            SESSION_HEADER,
            USER_ID_HEADER.lower(),
            "x-channel-id",
        ]
        if not isinstance(extra_allowed_headers, (list, tuple)):
            msg = "Expected CORS header names"
            raise TypeError(msg)
        for header in extra_allowed_headers:
            if not re.fullmatch(r"[a-zA-Z0-9!#$%&'*+.^_|~-]+", header) or header == "*":
                msg = "Invalid CORS header name"
                raise ValueError(msg)
            if header.lower() not in self.headers:
                self.headers.append(header.lower())
        paths = [path, path + "/stop"]
        if (
            not re.fullmatch(r"/[a-zA-Z0-9_./~-]+", path)
            or path.endswith("/")
            or "//" in path
            or any(part in (".", "..") for part in path.split("/"))
            or any(getattr(route, "path", None) in paths for route in app.routes)
        ):
            msg = "Invalid or already mounted AG-UI path"
            raise ValueError(msg)
        self.trusted_gateway = trusted_gateway
        self.path, self.namespace = path, namespace or path
        self.app, self.authenticate, self.execute = app, authenticate, execute
        self.resolve_session_scope = resolve_session_scope
        self.storage = storage or ThreadStore()
        self.max_body_bytes, self.body_timeout = max_body_bytes, body_timeout
        self.max_output_bytes, self.execution_timeout = max_output_bytes, execution_timeout
        self.max_requests, self.requests = max_requests or 64, 0
        self.stopping = False
        self.live: dict[str, _Run] = {}
        self.routes = [
            Route(p, self, methods=[method, "OPTIONS"])
            for p, method in zip(paths, self._methods, strict=True)
        ]
        app.routes.extend(self.routes)
        # One wrapper per app. Unmounted registrations must not retain stores or callbacks.
        if not hasattr(app.state, "_agui_registrations"):
            registrations: WeakSet[AguiAgent] = WeakSet()
            app.state._agui_registrations = registrations
            lifespan = app.router.lifespan_context

            @asynccontextmanager
            async def managed(application: AgentArtsRuntimeApp) -> AsyncIterator[Any]:
                async with lifespan(application) as state:
                    try:
                        yield state
                    finally:
                        await asyncio.gather(*(item.shutdown() for item in list(registrations)))

            app.router.lifespan_context = managed
        app.state._agui_registrations.add(self)

    async def shutdown(self) -> None:
        self.stopping = True
        runs = list(self.live.values())
        for run in runs:
            run.cancel()
        await asyncio.gather(*(r.done.wait() for r in runs))

    async def unmount(self) -> None:
        await self.shutdown()
        self.app.state._agui_registrations.discard(self)
        self.app.routes[:] = [
            r for r in self.app.routes if all(r is not route for route in self.routes)
        ]

    def _cors(self, request: Request, method: str) -> dict[str, str]:
        origin = request.headers.get("origin")
        if origin is None and request.method != "OPTIONS":
            return {}
        require(
            len(request.headers.getlist("origin")) == 1 and origin in self.origins,
            403,
            "ORIGIN_NOT_ALLOWED",
        )
        headers = {"access-control-allow-origin": origin, "vary": "Origin"}
        if request.method == "OPTIONS":
            requested = request.headers.getlist("access-control-request-headers")
            require(
                request.headers.getlist("access-control-request-method") == [method]
                and all(
                    h.strip().lower() in self.headers for raw in requested for h in raw.split(",")
                ),
                403,
                "PREFLIGHT_NOT_ALLOWED",
            )
            headers.update(
                {
                    "access-control-allow-methods": method,
                    "access-control-allow-headers": ", ".join(self.headers),
                    "access-control-max-age": "600",
                }
            )
        return headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        self.requests += 1
        cors = {}
        try:
            try:
                path = scope["path"].removeprefix(scope.get("root_path", ""))
                cors = self._cors(request, "POST")
                require(
                    path.endswith("/stop") or self.requests <= self.max_requests,
                    429,
                    "RUNTIME_CAPACITY_EXCEEDED",
                )
                response = (
                    Response(status_code=204)
                    if request.method == "OPTIONS"
                    else await self._handle(request, path)
                )
            except AguiInputError as exc:
                code = "INVALID_STOP" if path.endswith("/stop") else "INVALID_AG_UI_REQUEST"
                response = _error(400, code if exc.code == "INVALID_INPUT" else exc.code)
            except ProtocolFailure as exc:
                response = _error(exc.status, exc.code)
            except Exception:
                response = _error(500, "INTERNAL_ERROR")
            response.headers.update(cors)
            response.headers["cache-control"] = "no-cache"
            if isinstance(response, StreamingResponse):
                response.headers[SESSION_HEADER] = request.headers[SESSION_HEADER]
            await response(scope, receive, send)
        finally:
            self.requests -= 1

    async def _session_scope(self, request: Request, principal: tuple[str, str]) -> str | None:
        if self.resolve_session_scope is None:
            return None
        raw = await resolve(self.resolve_session_scope(request, principal))
        return identifier(raw, "sessionScope") if raw is not None else None

    async def _handle(self, request: Request, path: str) -> Response:
        require(not self.stopping, 503, "RUNTIME_DRAINING")
        try:
            ctx = await asyncio.wait_for(
                context(request, self.authenticate, self.trusted_gateway, agui=True), 5
            )
            principal = ctx.principal
            for item in principal:
                identifier(item, "principal")
        except ProtocolFailure:
            raise
        except Exception:
            raise ProtocolFailure(401, "UNAUTHENTICATED") from None
        body = await _body(request, self.max_body_bytes, self.body_timeout)
        stop = path == self.path + "/stop"
        invalid_input = "INVALID_STOP" if stop else "INVALID_AG_UI_REQUEST"
        require(isinstance(body, dict), 400, invalid_input)
        ids = {k: identifier(body.get(k), k) for k in ("threadId", "runId")}
        thread = ids["threadId"]
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thread), 400, invalid_input)
        require(len(ids["runId"]) <= 128, 400, invalid_input)
        require(ctx.session_id == thread, 400, "SESSION_ID_MISMATCH")
        try:
            scope = await asyncio.wait_for(self._session_scope(request, principal), 5)
        except Exception:
            raise ProtocolFailure(401, "UNAUTHENTICATED") from None
        key = _digest([self.namespace, principal, scope, thread])
        if stop:
            run = self.live.get(key)
            if run and run.current["id"] == ids["runId"]:
                run.cancel()
            else:
                require(
                    any(r["id"] == ids["runId"] for r in self.storage.read(key)["runs"]),
                    404,
                    "RUN_NOT_FOUND",
                )
            return Response(status_code=204)
        return await self._invoke(body, ctx, key, ids)

    async def _invoke(self, body: Event, ctx: Context, key: str, ids: Event) -> Response:
        check_input(body)
        after = attach_sequence(body)
        record = self.storage.read(key)
        old = next((r for r in record["runs"] if r["id"] == ids["runId"]), None)
        active = self.live.get(key)
        if after is not None:
            require(old is not None, 404, "RUN_NOT_FOUND")
            require("terminal" not in old and not old.get("failed"), 409, "RUN_ALREADY_TERMINAL")
            require(
                active is not None and active.current["id"] == ids["runId"], 404, "RUN_NOT_FOUND"
            )
            return active.response(after + 1)
        require(old is None, 409, "RUN_ALREADY_EXISTS")
        require(not active, 409, "SESSION_UNAVAILABLE")
        for msg in body["messages"]:
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for part in content:
                source = part.get("source", {})
                if source.get("type") == "data":
                    value = source["value"]
                    require(
                        len(value.rstrip("=")) * 6 // 8 <= 64 * 1024**2, 413, "PAYLOAD_TOO_LARGE"
                    )
        if isinstance(self, _TextAgent):
            _text_input(body)
        start = dict(type="RUN_STARTED", **ids)
        _resume(body, record["interrupts"])
        if body.get("parentRunId"):
            start["parentRunId"] = body["parentRunId"]
        current = {
            "id": ids["runId"],
            "state": deepcopy(body["state"]),
        }
        run = _Run(ctx, current, self.max_output_bytes)
        require(not self.stopping, 503, "RUNTIME_DRAINING")
        require(record.get("owner") not in _owners, 409, "SESSION_UNAVAILABLE")
        slots = self.app._invocation_semaphore
        require(not slots.locked(), 429, "RUNTIME_CAPACITY_EXCEEDED")
        await slots.acquire()
        try:
            record.update(owner=run.token, runs=record["runs"][-7:] + [current])
            self.storage.write(key, record)
            self.live[key] = _owners[run.token] = run
            run.task = asyncio.create_task(self._execute(run, key, record, body, start=start))
        except BaseException:
            slots.release()
            raise
        return run.response()

    async def _execute(
        self,
        run: _Run,
        key: str,
        record: Event,
        body: Event,
        *,
        start: Event,
    ) -> None:
        ctx, current = run.ctx, run.current
        timer = asyncio.get_running_loop().call_later(self.execution_timeout, run.cancel)
        agent = AgentContext(
            ctx,
            body,
            record,
            lambda: self.storage.write(key, record),
            run.publish,
            limit=self.max_output_bytes - len(encode(start)),
        )
        initial = current.copy()
        pending = record["interrupts"]

        async def work() -> Any:
            return await resolve(self.execute(body, agent))

        try:
            run.publish(start)
            skipped = ctx.cancelled.is_set()
            reply = {}
            if not skipped:
                run.worker = asyncio.create_task(work())
                try:
                    reply = await run.worker or {}
                except asyncio.CancelledError:
                    if not ctx.cancelled.is_set():
                        raise
            terminal = agent.finish(reply, {k: start[k] for k in ("threadId", "runId")})
            if ctx.cancelled.is_set():
                terminal = {
                    "type": "RUN_ERROR",
                    "code": "RUN_CANCELLED",
                    "message": "Run cancelled.",
                }
            current.update(terminal=terminal, state=agent.state)
            record.pop("owner", None)
            record.update(
                checkpoint=agent.checkpoint,
                interrupts=pending
                if skipped
                else terminal.get("outcome", {}).get("interrupts", []),
            )
            self.storage.write(key, record)
        except (Exception, asyncio.CancelledError) as exc:
            terminal = _FAILURE
            if not agent._failed:
                public = public_failure(exc)
                if public is not None and len(public) <= agent._budget:
                    terminal = json.loads(public)
            record.pop("owner", None)
            record.update(interrupts=pending, checkpoint=agent.checkpoint)
            if ctx.cancelled.is_set():
                terminal = {
                    "type": "RUN_ERROR",
                    "code": "RUN_CANCELLED",
                    "message": "Run cancelled.",
                }
            current.update(terminal=terminal, state=agent.state)
            try:
                self.storage.write(key, record)
            except Exception:
                terminal = _FAILURE
                try:
                    # Drop optional detail only after exhausting older runs. The original claim fit.
                    minimal = self.storage.read(key)
                    require(minimal.get("owner") == run.token, 500)
                    minimal.pop("owner")
                    minimal["runs"][-1] = dict(initial, failed=True)
                    self.storage.write(key, minimal)
                except Exception:
                    log.warning("AG-UI failure could not be persisted")
        finally:
            agent._finished = True
            timer.cancel()
            self.app._invocation_semaphore.release()
            self.live.pop(key, None)
            _owners.pop(run.token, None)
            if ctx.cancelled.is_set():
                terminal = {
                    "type": "RUN_ERROR",
                    "code": "RUN_CANCELLED",
                    "message": "Run cancelled.",
                }
            run.publish(terminal)
            run.done.set()
            run.changed.set()


def mount_agui_agent(app: AgentArtsRuntimeApp, **options: Any) -> AguiAgent:
    """Mount execution and stop routes. Return a handle for independent shutdown."""
    return AguiAgent(app, **options)


def create_agui_agent(
    app: AgentArtsRuntimeApp,
    *,
    authenticate: Callable[[Request], Any],
    execute: Callable[[Event, AgentContext], Any],
    **options: Any,
) -> ThreadStore:
    """Mount AG-UI with AguiAgent options and return its store for backwards compatibility."""
    return mount_agui_agent(app, authenticate=authenticate, execute=execute, **options).storage


def _text_input(body: Event) -> None:
    state = body.get("state", {})
    messages = body["messages"]
    require(
        not body["tools"]
        and not body.get("resume")
        and isinstance(state, dict)
        and not state
        and len(messages) <= 128
        and all(m["role"] in ("user", "assistant") and not m.get("toolCalls") for m in messages),
        400,
        "EXECUTOR_INPUT_UNSUPPORTED",
    )
    for i, message in enumerate(messages):
        value = message.get("content", "")
        if isinstance(value, list):
            require(all(p["type"] == "text" for p in value), 400, "EXECUTOR_INPUT_UNSUPPORTED")
            value = "".join(p["text"] for p in value)
        length = len(value.encode("utf-16-le")) // 2
        if length > 65536:
            msg = "Text content limit exceeded"
            raise AguiInputError(
                [
                    {
                        "path": ["messages", i, "content"],
                        "code": "too_big",
                        "message": msg,
                        "limit": 65536,
                        "actual": length,
                    }
                ],
                message=msg,
            )
        message["content"] = value


class _TextAgent(AguiAgent):
    """Validate restricted inputs before opening an SSE response."""


def create_agui_adapter(
    app: AgentArtsRuntimeApp,
    *,
    authenticate: Callable[[Request], Any],
    execute: Callable[[Event, AgentContext], Any],
    path: str = "/ag-ui/agent",
    trusted_gateway: bool = False,
    resolve_session_scope: Callable[[Request, tuple[str, str]], Any] | None = None,
    allowed_origins: Sequence[str] = (),
    extra_allowed_headers: Sequence[str] = (),
    max_body_bytes: int = 96 * 1024**2,
    max_output_bytes: int = 16 * 1024**2,
    body_timeout: float = 10,
    execution_timeout: float = 120,
    max_requests: int | None = None,
) -> AguiAgent:
    """Mount the text-only profile. Emit with ctx.emit_text or return a string."""

    async def invoke(body: Event, ctx: AgentContext) -> Event:
        result = await resolve(execute(body, ctx))
        require(result is None or isinstance(result, str), 500)
        if result and ctx._text_id is None:
            ctx.emit_text(result)
        if result is None:
            result = "".join(
                m.get("content", "") for m in ctx.messages if m.get("id") == ctx._text_id
            )
        return {"result": result}

    return _TextAgent(
        app,
        authenticate=authenticate,
        execute=invoke,
        path=path,
        trusted_gateway=trusted_gateway,
        resolve_session_scope=resolve_session_scope,
        allowed_origins=allowed_origins,
        extra_allowed_headers=extra_allowed_headers,
        max_body_bytes=max_body_bytes,
        max_output_bytes=max_output_bytes,
        body_timeout=body_timeout,
        execution_timeout=execution_timeout,
        max_requests=max_requests,
    )
