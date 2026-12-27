"""Optional AG-UI agent for AgentArtsRuntimeApp, with process-local ownership."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.types import Receive, Scope, Send

    from .app import AgentArtsRuntimeApp
    from .protocols import Context

from starlette.responses import StreamingResponse

from agentarts.sdk.utils.protocol_wire import check_event, check_input

from .protocols import ProtocolFailure, context, error, payload, require, resolve, sse


def encode(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


class ThreadStore:
    """One store per application process. Pass a private SQLite file for restart recovery."""

    def __init__(self, path: str | Path = ":memory:", encryption_key: bytes | None = None) -> None:
        self.cipher = None
        if encryption_key is not None:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            if len(encryption_key) != 32:
                msg = "Expected a 32-byte storage key"
                raise ValueError(msg)
            self.cipher = AESGCM(encryption_key)
        if str(path) != ":memory:":
            f = Path(path)
            if f.is_symlink() or f.parent.is_symlink():
                msg = "Invalid storage path"
                raise ValueError(msg)
            fd = os.open(f, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                if os.name == "posix" and os.fstat(fd).st_mode & 0o077:
                    msg = "Use a private store file with mode 0600"
                    raise ValueError(msg)
            finally:
                os.close(fd)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS runs (key TEXT PRIMARY KEY, value BLOB NOT NULL)"
        )

    def read(self, key: str) -> dict[str, Any]:
        row = self.db.execute("SELECT value FROM runs WHERE key=?", (key,)).fetchone()
        if not row:
            return {"runs": [], "interrupts": []}
        raw = row[0]
        if self.cipher:
            raw = self.cipher.decrypt(raw[:12], raw[12:], key.encode())
        return cast("dict[str, Any]", json.loads(raw))

    def write(self, key: str, record: dict[str, Any]) -> None:
        raw = encode(record)
        while len(raw) > 3 * 1024**2 and len(record["runs"]) > 1:
            record["runs"].pop(0)
            raw = encode(record)
        if self.cipher:
            nonce = os.urandom(12)
            raw = nonce + self.cipher.encrypt(nonce, raw, key.encode())
        count, size = self.db.execute(
            "SELECT count(*),sum(length(value)) FROM runs WHERE key<>?", (key,)
        ).fetchone()
        require(
            count < 1024 and len(raw) <= 4 * 1024**2 and (size or 0) + len(raw) <= 64 * 1024**2,
            503,
            "storage_full",
        )
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO runs VALUES (?,?)", (key, raw))

    def close(self) -> None:
        self.db.close()


class AgentContext:
    def __init__(
        self,
        ctx: Context,
        body: dict[str, Any],
        record: dict[str, Any],
        save: Callable[[], None],
        queue: asyncio.Queue[str | None],
        limit: int,
    ) -> None:
        self.principal, self.cancelled = ctx.principal, ctx.cancelled
        self.resume = body["resume"]
        self.state, self.messages = deepcopy(body["state"]), deepcopy(body["messages"])
        self.checkpoint = record.get("checkpoint")
        self._record, self._save = record, save
        self._queue, self._budget = queue, limit
        self._tools = {tool["name"] for tool in body["tools"]}
        self._text_id: str | None = None
        self._outcome: dict[str, Any] | None = None
        self._texts: dict[str, Any] = {}
        self._calls: dict[str, Any] = {}

    def emit(self, event: dict[str, Any]) -> None:
        check_event(event)
        kind = event["type"]
        require(
            not self.cancelled.is_set()
            and kind not in ("RUN_STARTED", "RUN_FINISHED", "RUN_ERROR"),
            500,
        )
        self._budget -= len(encode(event))
        require(self._budget >= 0, 500)
        if kind == "STATE_SNAPSHOT":
            self.state = deepcopy(event["snapshot"])
        elif kind == "STATE_DELTA":
            import jsonpatch  # type: ignore[import-untyped]

            self.state = jsonpatch.apply_patch(self.state, event["delta"])
        elif kind == "MESSAGES_SNAPSHOT":
            self.messages = deepcopy(event["messages"])
        elif kind == "TEXT_MESSAGE_START":
            mid = event["messageId"]
            require(mid not in self._texts, 500)
            msg = {"id": mid, "role": event.get("role", "assistant"), "content": ""}
            self._texts[mid] = msg
            self.messages.append(msg)
        elif kind == "TEXT_MESSAGE_CONTENT":
            self._texts[event["messageId"]]["content"] += event["delta"]
        elif kind == "TEXT_MESSAGE_END":
            self._texts.pop(event["messageId"])
        elif kind == "TOOL_CALL_START":
            tid = event["toolCallId"]
            fn = {"name": event["toolCallName"], "arguments": ""}
            self._calls[tid] = fn
            self.messages.append(
                {
                    "role": "assistant",
                    "id": event.get("parentMessageId", str(uuid4())),
                    "toolCalls": [{"id": tid, "type": "function", "function": fn}],
                }
            )
        elif kind == "TOOL_CALL_ARGS":
            self._calls[event["toolCallId"]]["arguments"] += event["delta"]
        elif kind == "TOOL_CALL_END":
            self._calls.pop(event["toolCallId"])
        elif kind == "TOOL_CALL_RESULT":
            self.messages.append(
                {
                    "role": "tool",
                    "id": event["messageId"],
                    "toolCallId": event["toolCallId"],
                    "content": deepcopy(event["content"]),
                }
            )
        self._queue.put_nowait(sse(event))

    def emit_text(self, delta: str) -> None:
        if self._text_id is None:
            self._text_id = str(uuid4())
            self.emit(
                {"type": "TEXT_MESSAGE_START", "messageId": self._text_id, "role": "assistant"}
            )
        self.emit({"type": "TEXT_MESSAGE_CONTENT", "messageId": self._text_id, "delta": delta})

    def call_tool(self, name: str, args: Any) -> str:
        require(name in self._tools, 500)
        ident = str(uuid4())
        self.emit({"type": "TOOL_CALL_START", "toolCallId": ident, "toolCallName": name})
        self.emit({"type": "TOOL_CALL_ARGS", "toolCallId": ident, "delta": encode(args).decode()})
        self.emit({"type": "TOOL_CALL_END", "toolCallId": ident})
        return ident

    def tool_result(self, ident: str, content: Any) -> None:
        self.emit(
            {
                "type": "TOOL_CALL_RESULT",
                "toolCallId": ident,
                "messageId": str(uuid4()),
                "content": content,
            }
        )

    async def save_checkpoint(self, value: Any) -> None:
        require(len(encode(value)) <= 256 * 1024, 500)
        self.checkpoint = self._record["checkpoint"] = deepcopy(value)
        self._save()

    def interrupt(self, interrupts: list[dict[str, Any]], checkpoint: Any = None) -> dict[str, Any]:
        if checkpoint is not None:
            require(len(encode(checkpoint)) <= 256 * 1024, 500)
            self.checkpoint = deepcopy(checkpoint)
        self._outcome = {"type": "interrupt", "interrupts": deepcopy(interrupts)}
        return {"outcome": self._outcome}


def create_agui_agent(
    app: AgentArtsRuntimeApp,
    *,
    authenticate: Callable[[Request], Any],
    execute: Callable[[dict[str, Any], AgentContext], Any],
    storage: ThreadStore | None = None,
    namespace: str | None = None,
    path: str = "/ag-ui",
    execution_timeout: float = 120,
    max_output_bytes: int = 1024**2,
    resolve_session_scope: Callable[[Request, tuple[str, str]], Any] | None = None,
) -> ThreadStore:
    """Mount the route before serving. Execute on the event loop using an async callback."""
    if not callable(authenticate) or not callable(execute) or execution_timeout <= 0:
        msg = "Invalid AG-UI settings"
        raise ValueError(msg)
    store = storage or ThreadStore()
    active: set[str] = set()
    slots = app._invocation_semaphore

    async def handle(request: Request) -> Response:
        try:
            ctx = await context(request, authenticate, agui=True)
            body = await payload(request)
            try:
                check_input(body)
            except (ValueError, TypeError):
                raise ProtocolFailure(400, "INVALID_INPUT") from None
            version = re.fullmatch(r"(\d+)\.\d+", body.get("protocolVersion", "1.0"))
            require(not version or version[1].lstrip("0") == "1", 400, "UNSUPPORTED_VERSION")
            ids = {"threadId": body["threadId"], "runId": body["runId"]}
            scope = None
            if resolve_session_scope is not None:
                scope = await resolve(resolve_session_scope(request, ctx.principal))
                require(scope is None or (isinstance(scope, str) and scope), 401, "UNAUTHENTICATED")
            key = hashlib.sha256(
                encode([namespace or path, ctx.principal, scope, ids["threadId"]])
            ).hexdigest()
            fingerprint = hashlib.sha256(encode(body)).hexdigest()
            require(key not in active, 409, "RUN_ALREADY_ACTIVE")
            record = store.read(key)
            start = dict(type="RUN_STARTED", protocolVersion="1.0", **ids)
            if body.get("parentRunId"):
                start["parentRunId"] = body["parentRunId"]
            for old in record["runs"]:
                if old["id"] == ids["runId"]:
                    require(old["fingerprint"] == fingerprint, 409, "RUN_CONFLICT")
                    require("terminal" in old, 409, "RUN_INTERRUPTED")
                    replay = [
                        start,
                        {"type": "MESSAGES_SNAPSHOT", "messages": old["messages"]},
                        {"type": "STATE_SNAPSHOT", "snapshot": old["state"]},
                        old["terminal"],
                    ]
                    return StreamingResponse(iter(map(sse, replay)), media_type="text/event-stream")
            resume = body.get("resume", [])
            require(
                isinstance(resume, list)
                and all(
                    isinstance(r, dict)
                    and isinstance(r.get("interruptId"), str)
                    and r.get("status") in ("resolved", "cancelled")
                    for r in resume
                )
            )
            answers = {r["interruptId"]: r for r in resume}
            require(len(answers) == len(resume), 400, "INVALID_RESUME")
            body["resume"] = []
            for item in record["interrupts"]:
                answer = answers.get(item["id"])
                if answer is None:
                    raise ProtocolFailure(400, "INCOMPLETE_RESUME")
                if item.get("expiresAt") and answer["status"] == "resolved":
                    expiry = datetime.fromisoformat(item["expiresAt"].replace("Z", "+00:00"))
                    require(expiry.timestamp() > time.time(), 400, "EXPIRED_INTERRUPT")
                body["resume"].append(answer)
            body.setdefault("state", record["runs"][-1]["state"] if record["runs"] else {})
            current = {
                "id": ids["runId"],
                "fingerprint": fingerprint,
                "state": body["state"],
                "messages": body["messages"],
            }
            record["runs"] = record["runs"][-7:] + [current]
            require(not slots.locked(), 503, "busy")
            store.write(key, record)
            await slots.acquire()
            active.add(key)
        except Exception as exc:
            return error(exc)

        queue: asyncio.Queue[str | None] = asyncio.Queue()

        def save() -> None:
            store.write(key, record)

        async def run() -> None:
            failure = {
                "type": "RUN_ERROR",
                "code": "EXECUTION_FAILED",
                "message": "Agent execution failed",
            }
            try:
                agent = AgentContext(ctx, body, record, save, queue, max_output_bytes)
                reply = (
                    await asyncio.wait_for(resolve(execute(body, agent)), execution_timeout) or {}
                )
                if agent._text_id:
                    agent.emit({"type": "TEXT_MESSAGE_END", "messageId": agent._text_id})
                require(not agent._texts and not agent._calls, 500)
                outcome = agent._outcome or reply.get("outcome", {"type": "success"})
                require(outcome["type"] in ("success", "cancelled", "interrupt"), 500)
                waiting = outcome["interrupts"] if outcome["type"] == "interrupt" else []
                if outcome["type"] == "interrupt":
                    require(waiting and len({x["id"] for x in waiting}) == len(waiting), 500)
                terminal = dict(type="RUN_FINISHED", outcome=outcome, **ids)
                if "result" in reply and outcome["type"] != "cancelled":
                    terminal["result"] = reply["result"]
                require(len(encode(terminal)) <= agent._budget, 500)
                current.update(terminal=terminal, state=agent.state, messages=agent.messages)
                record.update(checkpoint=agent.checkpoint, interrupts=waiting)
                save()
                queue.put_nowait(sse(terminal))
            except (Exception, asyncio.CancelledError):
                current.update(terminal=failure)
                try:
                    save()
                finally:
                    queue.put_nowait(sse(failure))
            finally:
                queue.put_nowait(None)

        async def stream() -> AsyncIterator[str]:
            task = asyncio.create_task(run())
            try:
                yield sse(start)
                while (part := await queue.get()) is not None:
                    yield part
            finally:
                ctx.cancelled.set()
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        class OwnedResponse(StreamingResponse):
            async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
                try:
                    await super().__call__(scope, receive, send)
                finally:
                    active.discard(key)
                    slots.release()

        return OwnedResponse(
            stream(),
            media_type="text/event-stream",
            headers={"cache-control": "no-store", "x-accel-buffering": "no"},
        )

    app.add_route(path, handle, methods=["POST"])
    return store
