"""Optional protocol routes. A host-supplied authenticator establishes the caller."""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import posixpath
import re
from collections.abc import Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from http.client import responses
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4
from weakref import WeakSet

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator, Awaitable, Callable

    from starlette.responses import Response
    from starlette.types import Receive, Scope, Send

    from .app import AgentArtsRuntimeApp

import anyio
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse

from agentarts.sdk.utils.protocol_wire import playground, redact

from .model import SESSION_HEADER, USER_ID_HEADER


class ProtocolFailure(Exception):
    def __init__(self, status: int, code: str) -> None:
        self.status, self.code = status, code


def require(ok: object, status: int = 400, code: str = "invalid_request") -> None:
    if not ok:
        raise ProtocolFailure(status, code)


async def resolve(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


@dataclass
class Context:
    principal: tuple[str, str]
    session_id: str | None
    user_id: str | None
    request_id: str = field(default_factory=lambda: str(uuid4()))
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)
    channel_id: str = "web"


@dataclass
class ChatExecution:
    events: AsyncIterable[dict[str, Any]]
    turn_id: str | None = None
    execution_done: Awaitable[Any] | None = None


async def context(
    request: Request,
    authenticate: Callable[[Request], Any],
    trusted: bool = False,
    agui: bool = False,
) -> Context:
    auth_headers = request.headers.getlist("authorization")
    require(
        len(auth_headers) <= 1 and all(0 < len(h) <= 4096 for h in auth_headers),
        401,
        "UNAUTHENTICATED",
    )
    if not trusted:
        auth = request.headers.get("authorization", "")
        require(auth, 401, "UNAUTHENTICATED")
        if re.match(r"(V11-HMAC-SHA256|SDK-ECDSA-P256-SHA256)\s", auth, re.I):
            require(request.headers.get("x-sdk-content-sha256") == "UNSIGNED-PAYLOAD")
            if request.url.path.endswith("/completions"):
                require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", request.headers.get("x-sdk-date", "")))
    try:
        principal = await resolve(authenticate(request))
    except Exception:
        raise ProtocolFailure(401, "UNAUTHENTICATED") from None
    require(
        isinstance(principal, tuple)
        and len(principal) == 2
        and all(isinstance(i, str) and i for i in principal),
        401,
        "UNAUTHENTICATED",
    )
    sid, uid = request.headers.get(SESSION_HEADER), request.headers.get(USER_ID_HEADER)
    require(
        len(request.headers.getlist(SESSION_HEADER)) <= 1
        and len(request.headers.getlist(USER_ID_HEADER)) <= 1
    )
    require(
        re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid or ""),
        400,
        "SESSION_ID_MISMATCH" if agui else "invalid_request",
    )
    require(uid is None or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", uid))
    ctx = Context(principal, sid, uid)
    if agui:
        channels = request.headers.getlist("x-channel-id")
        require(
            len(channels) <= 1
            and all(
                1 <= len(ch) <= 64 and not re.search(r"[\x00-\x1f\x7f]", ch) for ch in channels
            ),
            400,
            "INVALID_AG_UI_REQUEST",
        )
        if channels:
            ctx.channel_id = channels[0]
    return ctx


async def payload(request: Request, optional: bool = False) -> dict[str, Any]:
    async def read() -> bytearray:
        buf = bytearray()
        async for chunk in request.stream():
            require(len(buf) + len(chunk) <= 16 * 1024 * 1024, 413)
            buf.extend(chunk)
        return buf

    try:
        raw = await asyncio.wait_for(read(), 10)
        body = {} if optional and not raw else json.loads(raw)
        require(isinstance(body, dict))
        json.dumps(body, allow_nan=False, ensure_ascii=False).encode()
        return cast("dict[str, Any]", body)
    except asyncio.TimeoutError:
        raise ProtocolFailure(408, "TIMEOUT") from None
    except (RecursionError, ValueError):
        raise ProtocolFailure(400, "invalid_request") from None


def sse(data: Any, event: str | None = None, ident: str | None = None) -> str:
    prefix = ""
    if ident is not None:
        require(isinstance(ident, str) and re.fullmatch(r"[^\r\n\0]{0,128}", ident), 500)
        prefix += f"id: {ident}\n"
    if event:
        prefix += f"event: {event}\n"
    return (
        prefix
        + "data: "
        + json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n\n"
    )


def error(exc: Exception) -> JSONResponse:
    status, code = (
        (exc.status, exc.code) if isinstance(exc, ProtocolFailure) else (500, "internal_error")
    )
    if status == 500:
        code = "Internal Server Error"
    return JSONResponse({"code": status, "message": code}, status_code=status)


def _chat_error(exc: Exception, messages: Mapping[str, str] | None) -> JSONResponse:
    status = exc.status if isinstance(exc, ProtocolFailure) else 500
    if type(status) is not int or not 400 <= status <= 599:
        status = 500
    message = responses.get(status, "Request failed")
    body = {"code": status, "message": message}
    if messages is not None or status in (401, 404, 500):
        defaults = {401: "AgentArts.03005001", 404: "AgentArts.03005002", 500: "AgentArts.03005003"}
        if messages and isinstance(exc, ProtocolFailure) and exc.code in messages:
            body.update(error_code=exc.code, error_msg=messages[exc.code])
        elif status in defaults:
            body.update(error_code=defaults[status], error_msg=message)
    return JSONResponse(body, status_code=status)


class _ChatResponse(StreamingResponse):
    """Keep disconnect handling active while waiting for the first valid frame."""

    body_iterator: AsyncGenerator[bytes, None]
    messages: Mapping[str, str] | None = None

    async def stream_response(self, send: Send) -> None:
        try:
            try:
                first = await anext(self.body_iterator)
            except Exception as exc:
                response = _chat_error(exc, self.messages)
                await send(
                    {
                        "type": "http.response.start",
                        "status": response.status_code,
                        "headers": response.raw_headers,
                    }
                )
                await send({"type": "http.response.body", "body": response.body})
                return
            await send({"type": "http.response.start", "status": 200, "headers": self.raw_headers})
            await send({"type": "http.response.body", "body": first, "more_body": True})
            async for chunk in self.body_iterator:
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()


def _text(value: Any, limit: int = 128, minimum: int = 1, pattern: str | None = None) -> None:
    require(isinstance(value, str) and minimum <= len(value) <= limit)
    if pattern:
        require(re.fullmatch(pattern, value))


_DEFAULT_LIMITS = {
    "max_skills": 50,
    "max_plugins": 10,
    "max_mcp_servers": 10,
    "max_allowed_tools": 100,
}


def validate_playground(body: dict[str, Any], limits: Mapping[str, int] = _DEFAULT_LIMITS) -> None:
    def entries(obj: dict[str, Any], name: str, limit: int) -> list[Any]:
        items = obj.get(name, [])
        require(isinstance(items, list) and len(items) <= limit)
        return cast("list[Any]", items)

    def provider(obj: dict[str, Any]) -> None:
        if "credential_provider_name" in obj:
            _text(obj["credential_provider_name"], pattern=r"[A-Za-z0-9_-]+")

    _text(body.get("query"), 1048576)
    _text(body.get("system_prompt", ""), 32768, 0)
    for name in entries(body, "allowed_tools", limits["max_allowed_tools"]):
        _text(name)
    for group, limit in (("skills", limits["max_skills"]), ("plugins", limits["max_plugins"])):
        for item in entries(body, group, limit):
            require(isinstance(item, dict))
            archive = item.get("obs") if group == "skills" else item
            require(isinstance(archive, dict))
            _text(archive.get("name"))
            _text(archive.get("obs_url"), 16383, 8)
            require(re.match(r"https://.+", archive["obs_url"]))
            _text(archive.get("description", ""), 4096, 0)
            if group == "plugins":
                for key in ("id", "type"):
                    if key in item:
                        _text(item[key])
    if "model_config" in body:
        model = body["model_config"]
        require(isinstance(model, dict))
        _text(model.get("name"))
        _text(model.get("base_url"), 2048, 8)
        provider(model)
        require(type(model.get("use_model_proxy", False)) is bool)
        if "credential_provider_type" in model:
            require(model.get("use_model_proxy") and model["credential_provider_type"] == "api_key")
    tools = body.get("tools", {})
    require(isinstance(tools, dict))

    def endpoint(tool: dict[str, Any]) -> None:
        require(isinstance(tool, dict))
        _text(tool.get("endpoint"), 2048, 8)
        require(re.match(r"https://.+", tool["endpoint"]))
        provider(tool)

    for key in ("browser", "code_interpreter"):
        if key in tools:
            endpoint(tools[key])
            _text(tools[key].get("name"), 64, pattern=r"[a-zA-Z0-9_-]+")
    for server in entries(tools, "mcp_config", limits["max_mcp_servers"]):
        endpoint(server)
        _text(server.get("id"), pattern=r"(?i)[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
        _text(server.get("name"), pattern=r"[a-z][a-z0-9-]{0,38}[a-z0-9]")
        for key, expected in (
            ("auth_type", "api_key"),
            ("auth_location", "header"),
            ("auth_param_name", "Authorization"),
            ("protocol_type", "mcp"),
        ):
            require(server.get(key, expected) == expected)
        require(isinstance(server.get("protocol_configuration", {}), dict))


def validate_chat(body: dict[str, Any]) -> bool:
    if "query" in body:
        require(isinstance(body["query"], str) and len(body["query"]) <= 1048576)
        require(not {"status", "request_id", "answers", "source"}.intersection(body))
        skills = body.get("skills", [])
        require(
            isinstance(skills, list)
            and len(skills) <= 50
            and all(isinstance(x, str) and 0 < len(x) <= 64 for x in skills)
            and len(set(skills)) == len(skills)
        )
        if "project_dir" in body:
            path = body["project_dir"]
            require(
                isinstance(path, str)
                and len(path) <= 1000
                and path.startswith("/")
                and posixpath.normpath(path).strip("/")
                and not re.search(r"[\x00\n\r;|&$\\!{}\x60]", path)
            )
        return True
    require(
        isinstance(body.get("request_id"), str)
        and re.fullmatch(r"[^\r\n\0]{1,128}", body["request_id"])
    )
    require(
        body.get("source") in ("permission_interrupt", "confirm_interrupt", "ask_user_interrupt")
    )
    answers = body.get("answers", [])
    require(
        isinstance(answers, list)
        and (
            (body.get("status") == "skipped" and not answers)
            or (body.get("status") == "answered" and 1 <= len(answers) <= 4)
        )
    )
    for answer in answers:
        options = answer.get("selected_options") if isinstance(answer, dict) else None
        require(
            isinstance(options, list)
            and len(options) <= 50
            and all(isinstance(v, str) and 1 <= len(v) <= 512 for v in options)
            and len(set(options)) == len(options)
        )
        require(
            isinstance(answer.get("custom_input", ""), str)
            and len(answer.get("custom_input", "")) <= 1048576
        )
    return False


def history(page: dict[str, Any], idx: int, ctx: Context) -> StreamingResponse:
    total, messages = page["total_pages"], page["messages"]
    require(
        type(total) is int
        and 1 <= total <= 10000
        and isinstance(messages, list)
        and len(messages) <= 50,
        500,
    )
    base = {
        "session_id": ctx.session_id,
        "request_id": ctx.request_id,
        "page_idx": idx,
        "event_type": "history.message",
        "total_pages": total,
    }
    for msg in messages:
        kind = msg.get("event_type")
        if msg["role"] == "user":
            require(isinstance(msg.get("content"), str), 500)
        else:
            require(
                kind
                in (
                    None,
                    "chat.final",
                    "chat.error",
                    "chat.interrupt_result",
                    "chat.tool_call",
                    "chat.tool_result",
                    "chat.ask_user_question",
                    "chat.usage_summary",
                    "chat.usage_metadata",
                ),
                500,
            )
            if kind == "chat.tool_call" and "tool_call" in msg:
                _check_tool_event(kind, msg)
            if kind == "chat.tool_result" and "tool_result" in msg:
                result = msg["tool_result"]
                require(
                    result["tool_name"] in _TOOL_NAMES
                    and isinstance(result["result"], str)
                    and len(result["result"]) <= 4096
                    and isinstance(result["tool_call_id"], str)
                    and 1 <= len(result["tool_call_id"]) <= 128,
                    500,
                )
            if kind == "chat.ask_user_question" and "questions" in msg:
                _check_questions(msg["questions"])
        require(
            isinstance(msg.get("content", ""), str) and len(msg.get("content", "")) <= 1048576, 500
        )
        require(
            msg["role"] in ("user", "assistant")
            and msg.get("session_id", ctx.session_id) == ctx.session_id,
            500,
        )

    def encode(**fields: Any) -> str:
        return sse({**base, **fields}, "history.message", ctx.request_id)

    return StreamingResponse(
        iter([encode(message=m) for m in messages] + [encode(status="done")]),
        media_type="text/event-stream",
    )


_REQUIRED = {
    "chat.error",
    "chat.tool_call",
    "chat.tool_update",
    "chat.processing_status",
    "chat.usage_metadata",
    "chat.usage_summary",
    "context.usage",
    "chat.interrupt_result",
    "chat.invocation_paused",
}
_EVENTS = _REQUIRED | {
    "chat.ask_user_question",
    "chat.delta",
    "chat.reasoning",
    "chat.final",
    "chat.tool_result",
    "keepalive",
}


_TOOL_NAMES = ("read_file", "write_file", "edit_file", "bash", "list_files", "glob", "grep")


def _check_questions(items: Any) -> None:
    require(isinstance(items, list) and len(items) <= 4, 500)
    for item in items:
        require(
            isinstance(item, dict)
            and isinstance(item.get("question"), str)
            and 1 <= len(item["question"]) <= 4096
            and isinstance(item.get("header", ""), str)
            and len(item.get("header", "")) <= 256
            and type(item.get("multi_select", False)) is bool,
            500,
        )
        options = item.get("options", [])
        require(isinstance(options, list) and len(options) <= 4, 500)
        for option in options:
            require(
                isinstance(option, dict)
                and isinstance(option.get("label"), str)
                and 1 <= len(option["label"]) <= 256
                and isinstance(option.get("description", ""), str)
                and len(option.get("description", "")) <= 4096,
                500,
            )


def _check_tool_event(event: str, data: dict[str, Any]) -> None:
    def check_text(value: Any, limit: int, minimum: int = 1) -> None:
        require(
            isinstance(value, str) and minimum <= len(value) <= limit,
            500,
        )

    tool = data["tool_call"] if event == "chat.tool_call" else data
    name = "name" if event == "chat.tool_call" else "tool_name"
    if event != "chat.tool_result" or name in tool:
        check_text(tool[name], 256)
        require(tool[name] in _TOOL_NAMES, 500)
    if event != "chat.tool_result" or "tool_call_id" in tool:
        check_text(tool["tool_call_id"], 128)
    if event == "chat.tool_result":
        check_text(tool["result"], 4096)
    else:
        require(isinstance(tool.get("arguments", {}), dict), 500)
        if event == "chat.tool_call":
            check_text(tool.get("display_name", ""), 256, 0)
        else:
            require(tool["status"] in ("in_progress", "error"), 500)


def chat_frame(
    frame: dict[str, Any], ctx: Context, secrets: list[str]
) -> tuple[str, dict[str, Any], str | None, bool]:
    event, data, ident = frame["event"], dict(frame["data"]), frame.get("id")
    require(event in _EVENTS and ident in (None, "", ctx.request_id), 500)
    require(data.get("session_id", ctx.session_id) == ctx.session_id, 500)
    pause = event in ("chat.ask_user_question", "chat.invocation_paused")
    if pause:
        require(
            isinstance(data.get("request_id"), str)
            and re.fullmatch(r"[^\r\n\0]{1,128}", data["request_id"]),
            500,
        )
    else:
        require(data.get("request_id", ctx.request_id) == ctx.request_id, 500)
    inner = "chat.usage" if event == "context.usage" else event
    require(data.get("event_type", inner) == inner, 500)
    if event in _REQUIRED:
        data["event_type"] = inner
    data.setdefault("session_id", ctx.session_id)
    data.setdefault("request_id", ctx.request_id)
    if event == "context.usage":
        require(
            type(data["rate"]) in (int, float)
            and 0 <= data["rate"] <= 100
            and all(
                type(data[k]) is int and 0 <= data[k] <= 1000000
                for k in ("context_max", "tokens_used")
            ),
            500,
        )
    if event in ("chat.usage_metadata", "chat.usage_summary"):
        if event == "chat.usage_metadata":
            meta = data["metadata"]
            require(
                meta["result_type"] in ("text", "answer", "interrupt")
                and all(
                    type(meta[k]) in (int, float) and 0 <= meta[k] <= 600000
                    for k in ("total_latency_ms", "ttft_ms", "tpot_ms")
                ),
                500,
            )
            usage = meta["usage_metadata"]
            require(isinstance(usage["model_name"], str) and len(usage["model_name"]) <= 128, 500)
        else:
            usage = data["usage"]
        require(
            all(
                type(usage[k]) is int and 0 <= usage[k] <= 1000000
                for k in ("input_tokens", "output_tokens", "total_tokens")
            ),
            500,
        )
    if event in ("chat.processing_status", "chat.final"):
        require(
            all(type(data[k]) is bool for k in ("is_processing", "is_complete") if k in data), 500
        )
    if event.startswith("chat.tool_"):
        _check_tool_event(event, data)
    if event == "chat.interrupt_result":
        require(
            data["intent"] in ("pause", "resume", "cancel", "supplement")
            and type(data["success"]) is bool
            and isinstance(data["message"], str)
            and len(data["message"]) <= 4096,
            500,
        )
    if event == "chat.invocation_paused":
        require(data.get("awaiting_user_input") is True, 500)
    if event == "chat.error":
        data = redact(data, secrets)
        require(isinstance(data.get("error", ""), str) and len(data.get("error", "")) <= 4096, 500)
    if event in ("chat.delta", "chat.reasoning"):
        require(isinstance(data.get("content"), str) and len(data["content"]) <= 2048, 500)
    if event == "chat.final":
        require(
            isinstance(data.get("content", ""), str) and len(data.get("content", "")) <= 2048, 500
        )
        require(
            data.get("final_mode", "append") in ("append", "replace_turn", "patch_segment"), 500
        )
    if event == "chat.ask_user_question":
        _check_questions(data["questions"])
        require(
            data.get("source")
            in ("permission_interrupt", "confirm_interrupt", "ask_user_interrupt")
            and 1 <= len(data["questions"]) <= 4,
            500,
        )
    end = event in ("chat.final", "chat.error", "chat.ask_user_question") or (
        event == "chat.interrupt_result"
        and data.get("success") is True
        and data.get("intent") in ("cancel", "supplement")
    )
    return event, data, ident, end


@dataclass
class _Turn:
    request_id: str
    secrets: list[str]
    detached: bool = False
    finished: bool = False
    pending: _Question | None = None


@dataclass(eq=False)
class _Question:
    turn: _Turn
    ctx: Context
    internal: str
    alias: str
    source: str | None
    timer: asyncio.TimerHandle | None = None
    claimed: bool = False
    choices: list[tuple[bool, set[str]]] | None = None


class ManagedChatRegistration:
    """Tracks route and execution lifetime on the application's event loop."""

    def __init__(self, app: AgentArtsRuntimeApp, capacity: int, timeout: float) -> None:
        self._app = app
        self._capacity = capacity
        self._timeout = timeout
        self._questions: set[_Question] = set()
        self._index: dict[tuple[tuple[str, str], str | None, str], _Question] = {}
        self._active: dict[asyncio.Task[Any], asyncio.Event] = {}
        self._work: dict[asyncio.Future[Any], asyncio.Event] = {}
        self._closed = False

    def _forget(self, question: _Question) -> None:
        if question not in self._questions:
            return
        self._questions.remove(question)
        question.turn.pending = None
        if question.timer:
            question.timer.cancel()
        ctx = question.ctx
        for ident in (question.alias, question.internal):
            self._index.pop((ctx.principal, ctx.session_id, ident), None)

    def _finish(self, turn: _Turn) -> None:
        turn.finished = True
        if turn.pending:
            self._forget(turn.pending)

    def _expire(self, question: _Question) -> None:
        if question in self._questions:
            self._finish(question.turn)
            question.ctx.cancelled.set()

    def _sweep(self) -> None:
        now = asyncio.get_running_loop().time()
        for question in tuple(self._questions):
            if question.timer and question.timer.when() <= now:
                self._expire(question)

    def _publish(self, turn: _Turn, ctx: Context, internal: str, source: str | None) -> str:
        self._sweep()
        require(not turn.finished and not self._closed, 500)
        if turn.pending:
            if turn.pending.internal == internal:
                if source:
                    turn.pending.source = source
                return turn.pending.alias
            self._forget(turn.pending)
        alias = "playground-question-" + str(uuid4()) if turn.secrets else internal
        keys = {(ctx.principal, ctx.session_id, ident) for ident in (internal, alias)}
        require(len(self._questions) < self._capacity and keys.isdisjoint(self._index), 500)
        question = _Question(turn, ctx, internal, alias, source)
        if not turn.detached:
            question.timer = asyncio.get_running_loop().call_later(
                self._timeout, self._expire, question
            )
        self._questions.add(question)
        for key in keys:
            self._index[key] = question
        turn.pending = question
        return alias

    def _claim(self, ctx: Context, body: dict[str, Any]) -> _Question:
        # No await between lookup and reservation. A rejected opener can retry either key.
        self._sweep()
        item = self._index.get((ctx.principal, ctx.session_id, body["request_id"]))
        if not item or item.claimed or item.source != body["source"]:
            raise ProtocolFailure(404, "QUESTION_NOT_FOUND")
        if item.choices is not None and body["status"] == "answered":
            require(len(body["answers"]) <= len(item.choices))
            for answer, (multi, labels) in zip(body["answers"], item.choices, strict=False):
                selected = answer["selected_options"]
                require((multi or len(selected) <= 1) and set(selected) <= labels)
        item.claimed = True
        return item

    def _interrupt(self, ctx: Context, request_id: str) -> None:
        for question in tuple(self._questions):
            if (
                question.ctx.principal == ctx.principal
                and question.ctx.session_id == ctx.session_id
                and question.turn.request_id == request_id
            ):
                self._finish(question.turn)

    async def dispose(self) -> None:
        """Unmount routes, signal cancellation and wait for outstanding adapter cleanup."""
        if not self._closed:
            self._closed = True
            self._app.state._managed_chat_registrations.discard(self)
            self._app.routes[:] = [
                r for r in self._app.routes if getattr(r, "endpoint", None) is not self
            ]
            for question in tuple(self._questions):
                self._expire(question)
            for task, signal in list(self._active.items()):
                signal.set()
                task.cancel()
            for signal in self._work.values():
                signal.set()
        while self._active or self._work:
            await asyncio.gather(*self._active, *self._work, return_exceptions=True)

    _handle: Callable[[Request, asyncio.Event], Awaitable[Response]]
    _limits: dict[str, asyncio.Semaphore]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        route = request.url.path.rsplit("/", 1)[-1]
        limit = self._limits[route]
        if self._closed or limit.locked():
            response = _chat_error(ProtocolFailure(404 if self._closed else 503, "busy"), None)
            await response(scope, receive, send)
            return
        signal = asyncio.Event()

        async def serve() -> None:
            response = await self._handle(request, signal)
            await response(scope, receive, send)

        async with limit:
            task = asyncio.create_task(serve())
            self._active[task] = signal
            try:
                await task
            except asyncio.CancelledError:
                signal.set()
                if not self._closed:
                    raise
            finally:
                self._active.pop(task, None)


def mount_managed_chat_http(
    app: AgentArtsRuntimeApp,
    callbacks: Any,
    *,
    authenticate: Callable[[Request], Any],
    trusted_gateway: bool = False,
    heartbeat: float = 10,
    heartbeat_ms: int | None = None,
    max_requests: int = 64,
    playground_question_timeout_ms: int = 300000,
    playground_limits: Mapping[str, int] | None = None,
    playground_error_messages: Mapping[str, str] | None = None,
) -> ManagedChatRegistration:
    """Mount the Managed Chat routes. heartbeat_ms takes precedence over legacy heartbeat seconds."""
    if not callable(authenticate) or type(trusted_gateway) is not bool:
        raise ValueError("Invalid Managed Chat settings")
    for name in ("start_chat", "answer_question", "read_history", "interrupt"):
        if not callable(getattr(callbacks, name, None)):
            raise ValueError("Missing " + name)
    debug_callback = getattr(callbacks, "start_playground", None)
    if debug_callback is not None and not callable(debug_callback):
        raise ValueError("Invalid start_playground")
    tracked = callable(debug_callback)
    for value in (
        playground_question_timeout_ms,
        heartbeat_ms if heartbeat_ms is not None else 10000,
    ):
        if type(value) is not int or not 1 <= value <= 2147483647:
            raise ValueError("Invalid Managed Chat timer")
    if type(max_requests) is not int or not 1 <= max_requests <= 2**53 - 1:
        raise ValueError("Invalid max_requests")
    if heartbeat_ms is not None:
        heartbeat = heartbeat_ms / 1000
    if type(heartbeat) not in (int, float) or not math.isfinite(heartbeat) or heartbeat <= 0:
        raise ValueError("Invalid heartbeat")
    limits = _DEFAULT_LIMITS.copy()
    if playground_limits is not None:
        if not isinstance(playground_limits, Mapping):
            raise ValueError("Invalid playground_limits")
        for key, value in playground_limits.items():
            if key not in limits or type(value) is not int or not 0 <= value <= 2**53 - 1:
                raise ValueError("Invalid playground_limits")
            limits[key] = min(value, _DEFAULT_LIMITS[key])
    messages = dict(playground_error_messages or {})
    if any(not isinstance(k, str) or not isinstance(v, str) for k, v in messages.items()):
        raise ValueError("Invalid playground_error_messages")
    slots = app._invocation_semaphore
    capacity = app._invocation_executor._max_workers + max_requests
    registration = ManagedChatRegistration(app, capacity, playground_question_timeout_ms / 1000)

    async def handle(request: Request, signal: asyncio.Event) -> Response:
        held = False
        ticket = None
        action = request.url.path.rsplit("/", 1)[-1]
        debug = action == "playground"
        try:
            ctx = await context(request, authenticate, trusted_gateway)
            ctx.cancelled = signal
            if action == "history":
                pages = request.query_params.getlist("page_idx")
                require(len(pages) <= 1 and (not pages or re.fullmatch("[0-9]+", pages[0])))
                idx = int(pages[0].lstrip("0")[:6] or "0") if pages else 1
                require(1 <= idx <= 10000)
                return history(
                    await resolve(callbacks.read_history({"page_idx": idx, "page_size": 50}, ctx)),
                    idx,
                    ctx,
                )
            body = await payload(request, action == "interrupt")
            if action == "interrupt":
                intent = body.get("intent", "cancel")
                require(intent in ("cancel", "supplement", "pause", "resume"))
                reply = await resolve(callbacks.interrupt({"intent": intent}, ctx))
                require(
                    isinstance(reply["request_id"], str)
                    and 1 <= len(reply["request_id"]) <= 128
                    and type(reply["ok"]) is bool,
                    500,
                )
                success = True
                if "data" in reply:
                    receipt = reply["data"]["result"]
                    success = receipt["success"]
                    require(
                        receipt["intent"] == intent
                        and type(success) is bool
                        and receipt["event_type"] == "chat.interrupt_result"
                        and isinstance(receipt["message"], str)
                        and len(receipt["message"]) <= 512,
                        500,
                    )
                if reply["ok"] and success and intent in ("cancel", "supplement"):
                    registration._interrupt(ctx, reply["request_id"])
                return JSONResponse(reply)
            if debug:
                validate_playground(body, limits)
                try:
                    secrets = playground(body)
                except (ValueError, TypeError):
                    raise ProtocolFailure(400, "invalid_request") from None
                require(not {"status", "request_id", "answers", "source"}.intersection(body))
            else:
                secrets = []
            start = debug or validate_chat(body)
            turn = _Turn(ctx.request_id, secrets)
            if start:
                require(not slots.locked(), 503, "busy")
                await slots.acquire()
                held = True
            else:
                if tracked:
                    ticket = registration._claim(ctx, body)
                    turn = ticket.turn
                    body["request_id"] = ticket.internal
                ctx.request_id = body["request_id"]

            async def open_stream() -> ChatExecution:
                if debug:
                    source = callbacks.start_playground(body, ctx, request.headers)
                elif start:
                    source = callbacks.start_chat(body, ctx)
                else:
                    source = callbacks.answer_question(body, ctx)
                source = await resolve(source)
                return source if isinstance(source, ChatExecution) else ChatExecution(source)

            async def disconnected() -> None:
                while (await request.receive())["type"] != "http.disconnect":
                    pass

            async def drain_late_opener(reserved: _Question | None) -> None:
                # A disconnected opener can still transfer ownership to a durable execution.
                try:
                    try:
                        late = await opener
                    except BaseException:
                        if reserved:
                            reserved.claimed = False
                        raise
                    if reserved:
                        registration._forget(reserved)
                    done = (
                        asyncio.ensure_future(late.execution_done)
                        if late.execution_done is not None
                        else None
                    )
                    try:
                        close = getattr(aiter(late.events), "aclose", None)
                        if close is not None:
                            await close()
                    finally:
                        if done is not None:
                            await done
                finally:
                    if start:
                        slots.release()

            opener = asyncio.create_task(open_stream())
            disconnect = asyncio.create_task(disconnected())
            try:
                await asyncio.wait([opener, disconnect], return_when=asyncio.FIRST_COMPLETED)
                if disconnect.done():
                    raise asyncio.CancelledError
            except asyncio.CancelledError:
                signal.set()
                cleanup = asyncio.create_task(drain_late_opener(ticket))
                registration._work[cleanup] = signal
                held = False
                ticket = None

                def drained(task: asyncio.Task[None]) -> None:
                    registration._work.pop(task, None)
                    if not task.cancelled():
                        task.exception()

                cleanup.add_done_callback(drained)
                raise
            finally:
                disconnect.cancel()
            execution = opener.result()
            if ticket:
                registration._forget(ticket)
                ticket = None
            if execution.execution_done is not None:
                done = asyncio.ensure_future(execution.execution_done)
                registration._work[done] = signal
                if start:
                    turn.detached = True
                    held = False

                def finished(task: asyncio.Future[Any]) -> None:
                    registration._work.pop(task, None)
                    if start:
                        registration._finish(turn)
                        slots.release()
                    if not task.cancelled():
                        task.exception()

                done.add_done_callback(finished)

            if not start and execution.turn_id is not None:
                ident = execution.turn_id
                if (
                    not isinstance(ident, str)
                    or not re.fullmatch(r"[^\r\n\0]{1,128}", ident)
                    or len(ident.encode("utf-16-le", "surrogatepass")) > 256
                    or (tracked and ident != turn.request_id)
                ):
                    ctx.cancelled.set()
                    raise ProtocolFailure(500, "invalid_turn")
                ctx = replace(ctx, request_id=ident)

            async def stream() -> AsyncGenerator[bytes, None]:
                events = task = None
                completed = started = asking = False
                public_id = turn.request_id if turn.secrets else ctx.request_id
                correlation = {"session_id": ctx.session_id, "request_id": public_id}
                try:
                    events = aiter(execution.events)
                    while True:
                        task = asyncio.ensure_future(anext(events))
                        while not (await asyncio.wait([task], timeout=heartbeat))[0]:
                            started = True
                            yield sse(correlation, "keepalive", public_id).encode()
                        event, data, ident, end = chat_frame(task.result(), ctx, turn.secrets)
                        asking = event == "chat.ask_user_question"
                        if tracked and (asking or event == "chat.invocation_paused"):
                            data["request_id"] = registration._publish(
                                turn,
                                ctx,
                                data["request_id"],
                                data.get("source") if asking else None,
                            )
                            if asking and turn.pending:
                                turn.pending.choices = [
                                    (
                                        q.get("multi_select", False),
                                        {o["label"] for o in q.get("options", [])},
                                    )
                                    for q in data["questions"]
                                ]
                        elif data.get("request_id") == ctx.request_id:
                            data["request_id"] = public_id
                        if ident == ctx.request_id:
                            ident = public_id
                        chunk = sse(data, event, ident).encode()
                        started = True
                        yield chunk
                        if end:
                            completed = True
                            break
                except Exception:
                    signal.set()
                    if not started:
                        raise
                    yield sse(
                        dict(correlation, event_type="chat.error", error="Internal Server Error"),
                        "chat.error",
                        public_id,
                    ).encode()
                finally:
                    if not completed:
                        signal.set()
                    if not completed or not asking:
                        registration._finish(turn)
                    try:
                        with anyio.CancelScope(shield=True):
                            if task and not task.done():
                                task.cancel()
                                await asyncio.gather(task, return_exceptions=True)
                            close = getattr(events, "aclose", None)
                            if close is not None:
                                await close()
                    finally:
                        if held:
                            slots.release()

            response = _ChatResponse(
                stream(), media_type="text/event-stream", headers={"cache-control": "no-cache"}
            )
            response.messages = messages if debug else None
            return response
        except BaseException as exc:
            if held:
                slots.release()
            if ticket:
                ticket.claimed = False
            if not isinstance(exc, Exception):
                raise
            return _chat_error(exc, messages if debug else None)

    if not hasattr(app.state, "_managed_chat_registrations"):
        registrations: WeakSet[ManagedChatRegistration] = WeakSet()
        app.state._managed_chat_registrations = registrations
        lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def managed(application: AgentArtsRuntimeApp) -> AsyncIterator[Any]:
            async with lifespan(application) as state:
                try:
                    yield state
                finally:
                    await asyncio.gather(*(item.dispose() for item in list(registrations)))

        app.router.lifespan_context = managed
    app.state._managed_chat_registrations.add(registration)
    registration._handle = handle
    registration._limits = {}
    for action in ("completions", "interrupt", "history", "playground"):
        if action != "playground" or tracked:
            registration._limits[action] = asyncio.Semaphore(
                capacity if action == "completions" else max_requests
            )
            app.add_route(
                "/v1/chat/" + action,
                registration,
                methods=["GET" if action == "history" else "POST"],
            )
    return registration
