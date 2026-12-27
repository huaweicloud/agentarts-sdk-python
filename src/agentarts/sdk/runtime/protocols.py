"""Optional protocol routes. A host-supplied authenticator establishes the caller."""

from __future__ import annotations

import asyncio
import inspect
import json
import posixpath
import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable

    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.types import Send

    from .app import AgentArtsRuntimeApp

import anyio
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
    if not trusted and not agui:
        auth = request.headers.get("authorization", "")
        require(auth, 401, "UNAUTHENTICATED")
        require(len(auth) <= 4096)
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
    require((agui and sid is None) or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid or ""))
    require(uid is None or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", uid))
    return Context(principal, sid, uid)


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
        return cast("dict[str, Any]", body)
    except asyncio.TimeoutError:
        raise ProtocolFailure(408, "TIMEOUT") from None
    except ValueError:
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


class _ChatResponse(StreamingResponse):
    """Keep disconnect handling active while waiting for the first valid frame."""

    body_iterator: AsyncGenerator[bytes, None]

    async def stream_response(self, send: Send) -> None:
        try:
            try:
                first = await anext(self.body_iterator)
            except Exception:
                response = error(ProtocolFailure(500, "internal_error"))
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
    # JavaScript string limits are measured in UTF-16 code units.
    require(
        isinstance(value, str)
        and minimum <= len(value.encode("utf-16-le", "surrogatepass")) // 2 <= limit
    )
    if pattern:
        require(re.fullmatch(pattern, value))


def validate_playground(body: dict[str, Any]) -> None:
    def entries(obj: dict[str, Any], name: str, limit: int) -> list[Any]:
        items = obj.get(name, [])
        require(isinstance(items, list) and len(items) <= limit)
        return cast("list[Any]", items)

    def provider(obj: dict[str, Any]) -> None:
        if "credential_provider_name" in obj:
            _text(obj["credential_provider_name"], pattern=r"[A-Za-z0-9_-]+")

    _text(body.get("query"), 1048576)
    _text(body.get("system_prompt", ""), 32768, 0)
    for name in entries(body, "allowed_tools", 100):
        _text(name)
    for group, limit in (("skills", 50), ("plugins", 10)):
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
    for server in entries(tools, "mcp_config", 50):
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
    if event == "context.usage":
        data.setdefault("request_id", ctx.request_id)
    if event == "chat.error":
        data = redact(data, secrets)
    if event in ("chat.delta", "chat.reasoning"):
        require(isinstance(data.get("content"), str) and len(data["content"]) <= 2048, 500)
    if event == "chat.final":
        require(
            data.get("final_mode", "append") in ("append", "replace_turn", "patch_segment"), 500
        )
    if event == "chat.ask_user_question":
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


def mount_managed_chat_http(
    app: AgentArtsRuntimeApp,
    callbacks: Any,
    *,
    authenticate: Callable[[Request], Any],
    trusted_gateway: bool = False,
    heartbeat: float = 10,
) -> None:
    """Mount Chat on AgentArtsRuntimeApp. Adapters must atomically authorize and consume answers."""
    if not callable(authenticate) or type(trusted_gateway) is not bool or heartbeat <= 0:
        msg = "Invalid Managed Chat settings"
        raise ValueError(msg)
    for name in ("start_chat", "answer_question", "read_history", "interrupt"):
        if not callable(getattr(callbacks, name, None)):
            raise ValueError("Missing " + name)
    slots = app._invocation_semaphore
    pending: dict[tuple[Any, str], tuple[str, str, list[str], str | None]] = {}
    tasks: set[asyncio.Future[Any]] = set()

    async def handle(request: Request) -> Response:
        held = False
        ticket = None
        try:
            ctx = await context(request, authenticate, trusted_gateway)
            scope = (ctx.principal, ctx.session_id)
            action = request.url.path.rsplit("/", 1)[-1]
            if action == "history":
                pages = request.query_params.getlist("page_idx")
                require(len(pages) <= 1 and (not pages or re.fullmatch("[0-9]{1,10}", pages[0])))
                idx = int(pages[0]) if pages else 1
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
                require(isinstance(reply["request_id"], str) and type(reply["ok"]) is bool, 500)
                if "data" in reply:
                    require(reply["data"]["result"]["intent"] == intent, 500)
                if reply["ok"] and intent in ("cancel", "supplement"):
                    for key, info in list(pending.items()):
                        if key[0] == scope and info[1] == reply["request_id"]:
                            pending.pop(key, None)
                return JSONResponse(reply)
            debug = action == "playground"
            if debug:
                validate_playground(body)
                try:
                    secrets = playground(body)
                except (ValueError, TypeError):
                    raise ProtocolFailure(400, "invalid_request") from None
                require(not {"status", "request_id", "answers", "source"}.intersection(body))
            else:
                secrets = []
            start = debug or validate_chat(body)
            original = None
            if start:
                require(not slots.locked(), 503, "busy")
                await slots.acquire()
                held = True
                source = await resolve(
                    callbacks.start_playground(body, ctx, request.headers)
                    if debug
                    else callbacks.start_chat(body, ctx)
                )
            else:
                key = (scope, body["request_id"])
                if callable(getattr(callbacks, "start_playground", None)):
                    require(
                        key in pending and pending[key][3] == body["source"],
                        404,
                        "QUESTION_NOT_FOUND",
                    )
                    ticket = pending.pop(key)
                    body["request_id"], original, secrets, _ = ticket
                ctx.request_id = body["request_id"]
                source = await resolve(callbacks.answer_question(body, ctx))
                if ticket:
                    assert original is not None
                    ctx = replace(ctx, request_id=original)
                    ticket = None
            execution = source if isinstance(source, ChatExecution) else ChatExecution(source)
            if not start and execution.turn_id is not None:
                turn = execution.turn_id
                if (
                    not isinstance(turn, str)
                    or not re.fullmatch(r"[^\r\n\0]{1,128}", turn)
                    or len(turn.encode("utf-16-le", "surrogatepass")) > 256
                    or (original is not None and turn != original)
                ):
                    ctx.cancelled.set()
                    raise ProtocolFailure(500, "invalid_turn")
                ctx = replace(ctx, request_id=turn)
            done = None
            if execution.execution_done is not None:
                done = asyncio.ensure_future(execution.execution_done)
                tasks.add(done)
                done.add_done_callback(tasks.discard)
                done.add_done_callback(lambda task: None if task.cancelled() else task.exception())

            async def stream() -> AsyncGenerator[bytes, None]:
                events = task = None
                completed = started = False
                rollback: Callable[[], None] | None = None
                correlation = {"session_id": ctx.session_id, "request_id": ctx.request_id}
                try:
                    events = aiter(execution.events)
                    while True:
                        task = asyncio.ensure_future(anext(events))
                        while not (await asyncio.wait([task], timeout=heartbeat))[0]:
                            started = True
                            yield sse(correlation, "keepalive", ctx.request_id).encode()
                        event, data, ident, end = chat_frame(task.result(), ctx, secrets)
                        asking = event == "chat.ask_user_question"
                        if callable(getattr(callbacks, "start_playground", None)) and asking:
                            require(len(pending) < 1024, 503)
                            alias = (
                                "playground-question-" + str(uuid4())
                                if secrets
                                else data["request_id"]
                            )
                            require((scope, alias) not in pending, 500)
                            pending[scope, alias] = (
                                data["request_id"],
                                ctx.request_id,
                                secrets,
                                data.get("source"),
                            )

                            def remove_question(
                                timeout: bool = False,
                                k: tuple[Any, str] = (scope, alias),
                                entry: tuple[str, str, list[str], str | None] = pending[
                                    scope, alias
                                ],
                            ) -> None:
                                if pending.get(k) is entry:
                                    pending.pop(k, None)
                                    if timeout:
                                        ctx.cancelled.set()

                            rollback = remove_question
                            if done is None:
                                asyncio.get_running_loop().call_later(300, remove_question, True)
                            else:

                                def finished(
                                    _: asyncio.Future[Any],
                                    clear: Callable[..., None] = remove_question,
                                ) -> None:
                                    clear()

                                done.add_done_callback(finished)
                            data["request_id"] = alias
                        chunk = sse(data, event, ident).encode()
                        started = True
                        yield chunk
                        if end:
                            completed = True
                            break
                except Exception:
                    ctx.cancelled.set()
                    if not started:
                        raise
                    yield sse(
                        dict(correlation, event_type="chat.error", error="Internal Server Error"),
                        "chat.error",
                        ctx.request_id,
                    ).encode()
                finally:
                    if not completed:
                        ctx.cancelled.set()
                        if rollback is not None:
                            rollback()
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
                            if done is not None:
                                done.add_done_callback(lambda _: slots.release())
                            else:
                                slots.release()

            return _ChatResponse(
                stream(), media_type="text/event-stream", headers={"cache-control": "no-cache"}
            )
        except BaseException as exc:
            if held:
                slots.release()
            if ticket:
                pending[key] = ticket
            if not isinstance(exc, Exception):
                raise
            return error(exc)

    for action in ("completions", "interrupt", "history", "playground"):
        if action != "playground" or callable(getattr(callbacks, "start_playground", None)):
            app.add_route(
                "/v1/chat/" + action, handle, methods=["GET" if action == "history" else "POST"]
            )
