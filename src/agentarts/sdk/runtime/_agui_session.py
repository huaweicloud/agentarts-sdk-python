"""AG-UI sequence validation, chunk expansion and replay snapshot reduction."""

from __future__ import annotations

import re
from copy import deepcopy
from typing import TYPE_CHECKING, Any
from uuid import uuid4
from weakref import WeakKeyDictionary

from agentarts.sdk.utils.agui_input import is_tool_content
from agentarts.sdk.utils.protocol_wire import check_event

from ._agui_wire import encode
from .protocols import require

if TYPE_CHECKING:
    from collections.abc import Callable

    from .protocols import Context

Event = dict[str, Any]
_USAGE = {
    "model",
    "provider",
    "inputTokens",
    "outputTokens",
    "totalTokens",
    "reasoningTokens",
    "cachedInputTokens",
    "cacheWriteInputTokens",
}
_CHUNKS = {
    "TEXT_MESSAGE_CHUNK": ("TEXT_MESSAGE", "messageId", ("role", "name")),
    "REASONING_MESSAGE_CHUNK": ("REASONING_MESSAGE", "messageId", ()),
    "TOOL_CALL_CHUNK": ("TOOL_CALL", "toolCallId", ("toolCallName", "parentMessageId")),
}


def usage_fields(usage: Any) -> Event:
    require(len(encode(usage)) <= 256 * 1024, 500)
    check_event({"type": "RUN_ERROR", "message": "", "usage": usage})
    return {"usage": [{k: v for k, v in item.items() if k in _USAGE} for item in usage]}


class AguiExecutionError(Exception):
    """Opt in to a public failure. Only pass code and message safe for clients."""

    def __init__(self, code: str, message: str, usage: list[Event] | None = None) -> None:
        if (
            not isinstance(code, str)
            or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{0,127}", code)
            or not isinstance(message, str)
            or not message.strip()
            or len(message.encode("utf-16-le")) > 2048
            or re.search(r"[\x00-\x1f\x7f]", message)
        ):
            msg = "Invalid public AG-UI execution error"
            raise TypeError(msg)
        super().__init__(message)
        self.code, self.message = code, message
        fields = {} if usage is None else usage_fields(usage)
        _public_failures[self] = encode(
            {"type": "RUN_ERROR", "message": message, "code": code, **fields}
        )


_public_failures: WeakKeyDictionary[AguiExecutionError, bytes] = WeakKeyDictionary()


def public_failure(exc: BaseException) -> bytes | None:
    return _public_failures.get(exc) if type(exc) is AguiExecutionError else None


def interrupts(items: Any) -> list[Event]:
    require(isinstance(items, list) and items, 500)
    for item in items:
        require(
            isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and item["id"]
            and isinstance(item.get("reason"), str),
            500,
        )
        for field in ("expiresAt", "subagentRunId"):
            require(field not in item or isinstance(item[field], str), 500)
    require(len({x["id"] for x in items}) == len(items), 500)
    return deepcopy(items)


def _metadata(target: Event, event: Event) -> None:
    if "metadata" in event:
        target.setdefault("metadata", {}).update(deepcopy(event["metadata"]))


def _patch(value: Any, patch: list) -> Any:
    import jsonpatch  # type: ignore[import-untyped]

    return jsonpatch.apply_patch(value, patch)


class AgentContext:
    def __init__(
        self,
        ctx: Context,
        body: Event,
        record: Event,
        save: Callable[[], None],
        publish: Callable[[Event], None],
        *,
        limit: int,
    ) -> None:
        self.principal, self.cancelled = ctx.principal, ctx.cancelled
        self.session_id = ctx.session_id
        self.user_id = ctx.user_id
        self.channel_id = ctx.channel_id
        self.resume = body["resume"]
        self.state, self.messages = deepcopy(body["state"]), deepcopy(body["messages"])
        self.checkpoint = deepcopy(record.get("checkpoint"))
        self._record, self._save = record, save
        self._publish, self._budget = publish, limit
        self._text_id: str | None = None
        self._outcome: Event | None = None
        self._open: dict[tuple[str, str], str | None] = {}
        self._steps: set[tuple[str | None, str]] = set()
        self._children: set[str] = set()
        self._closed: set[str] = set()
        self._pending: dict[str | None, Event] = {}
        self._replace_args: set[str] = set()
        self._failed = self._finished = False
        self._index()

    def _index(self) -> None:
        self._by_id = {m["id"]: m for m in self.messages}
        self._calls = {c["id"]: (m, c) for m in self.messages for c in m.get("toolCalls", [])}

    def _append(self, message: Event) -> None:
        self._by_id[message["id"]] = message
        self.messages.append(message)

    def emit(self, event: Event) -> None:
        require(not (self._finished or self._failed), 500)
        try:
            if event.get("type") == "TOOL_CALL_RESULT" and not is_tool_content(event["content"]):
                event = {**event, "content": encode(event["content"]).decode()}
            check_event(event)
            kind = event["type"]
            require(not kind.startswith("RUN_"), 500)
            if kind in _CHUNKS:
                self._chunk(event)
                return
            if kind == "MESSAGES_SNAPSHOT":
                self._flush_all()
            elif kind not in {
                "RAW",
                "ACTIVITY_SNAPSHOT",
                "ACTIVITY_DELTA",
                "REASONING_ENCRYPTED_VALUE",
                "SUBAGENT_STARTED",
            }:
                self._flush(event.get("subagentRunId"))
            self._send(deepcopy(event))
        except Exception:
            self._failed = True
            raise

    def _flush_all(self) -> None:
        for owner in list(self._pending):
            self._flush(owner)

    def _flush(self, owner: str | None) -> None:
        pending = self._pending.pop(owner, None)
        if pending:
            self._send(
                {
                    "type": pending["type"] + "_END",
                    **{
                        k: v
                        for k, v in pending.items()
                        if k in ("subagentRunId", "messageId", "toolCallId")
                    },
                }
            )

    def _chunk(self, event: Event) -> None:
        family, field, attributes = _CHUNKS[event["type"]]
        owner = event.get("subagentRunId")
        ident = event.get(field)
        # A continuation may omit its owner only if its open stream is unambiguous.
        candidates = [
            key
            for key, value in self._pending.items()
            if value["type"] == family and (ident is None or value[field] == ident)
        ]
        if ident is not None and candidates:
            require(owner is None or owner == candidates[0], 500)
            owner = candidates[0]
        elif owner is None and ident is None and None not in candidates:
            require(len(candidates) == 1, 500)
            owner = candidates[0]
        pending = self._pending.get(owner)
        meta = {k: event[k] for k in ("timestamp", "metadata", "rawEvent") if k in event}
        new = not pending or pending["type"] != family or ident not in (None, pending[field])
        if new:
            self._flush(owner)
            require(ident is not None, 500)
            pending = {"type": family, field: ident}
            if owner is not None:
                pending["subagentRunId"] = owner
            start = {k: event[k] for k in attributes if k in event}
            if family != "TOOL_CALL":
                start.setdefault("role", "assistant" if family == "TEXT_MESSAGE" else "reasoning")
            self._pending[owner] = {**pending, **start}
            self._send({**pending, **start, **meta, "type": family + "_START"})
        else:
            require(all(k not in event or event[k] == pending.get(k) for k in attributes), 500)
        if "delta" in event or "rawEvent" in event or (not new and "metadata" in event):
            suffix = "_ARGS" if family == "TOOL_CALL" else "_CONTENT"
            content = {k: v for k, v in pending.items() if k in (field, "subagentRunId")}
            self._send(
                {**content, **meta, "type": family + suffix, "delta": event.get("delta", "")}
            )

    def _send(self, event: Event) -> None:
        check_event(event)
        size = len(encode(event))
        require(size <= 1024**2, 500)
        self._budget -= size
        require(self._budget >= 0, 500)
        self._reduce(event)
        self._publish(event)

    def _reduce(self, event: Event) -> None:
        kind = event["type"]
        owner = event.get("subagentRunId")
        mid = event.get("messageId")
        message = self._by_id.get(mid)
        if kind == "STATE_SNAPSHOT":
            self.state = event["snapshot"]
        elif kind == "STATE_DELTA":
            self.state = _patch(self.state, event["delta"])
        elif kind == "MESSAGES_SNAPSHOT":
            incoming = {m["id"]: m for m in event["messages"]}
            roles = {m["role"] for m in incoming.values()}
            self.messages = [
                incoming.pop(m["id"], m)
                for m in self.messages
                if m["id"] in incoming
                or (m["role"] in ("reasoning", "activity") and m["role"] not in roles)
            ]
            self.messages.extend(incoming.values())
            self._index()
        elif kind == "STEP_STARTED":
            step = (owner, event["stepName"])
            require(step not in self._steps, 500)
            self._steps.add(step)
        elif kind == "STEP_FINISHED":
            self._steps.remove((owner, event["stepName"]))
        elif kind == "SUBAGENT_STARTED":
            parent = event.get("parentSubagentRunId")
            require(owner not in self._children and owner not in self._closed, 500)
            require(parent is None or parent in self._children or parent in self._closed, 500)
            self._children.add(owner)
        elif kind in ("SUBAGENT_FINISHED", "SUBAGENT_ERROR"):
            self._children.remove(owner)
            self._closed.add(owner)
        elif kind == "ACTIVITY_SNAPSHOT":
            if message is None or event.get("replace", True):
                activity = {
                    "role": "activity",
                    "id": mid,
                    "activityType": event["activityType"],
                    "content": event["content"],
                }
                if owner is not None:
                    activity["subagentRunId"] = owner
                _metadata(activity, event)
                if message is None:
                    self._append(activity)
                else:
                    self.messages[self.messages.index(message)] = activity
                    self._index()
        elif kind == "ACTIVITY_DELTA":
            if message and message["role"] == "activity":
                require(owner is None or owner == message.get("subagentRunId"), 500)
                _metadata(message, event)
                try:
                    message["content"] = _patch(message["content"], event["patch"])
                    message["activityType"] = event["activityType"]
                except Exception:
                    # Stale activity patches are advisory and do not invalidate state.
                    return
        elif kind == "REASONING_ENCRYPTED_VALUE":
            ident = event["entityId"]
            target = self._by_id.get(ident)
            if event["subtype"] == "tool-call":
                target = None
                if ident in self._calls:
                    message, target = self._calls[ident]
                    require(owner is None or owner == message.get("subagentRunId"), 500)
            elif target:
                require(owner is None or owner == target.get("subagentRunId"), 500)
            if target and target.get("role") != "activity":
                target["encryptedValue"] = event["encryptedValue"]
        elif kind == "TOOL_CALL_RESULT":
            self._result(event)
        elif kind not in ("RAW", "CUSTOM"):
            self._sequence(event)

    def _sequence(self, event: Event) -> None:
        family, action = event["type"].rsplit("_", 1)
        owner = event.get("subagentRunId")
        ident = event["toolCallId" if family == "TOOL_CALL" else "messageId"]
        key = family, ident
        if action == "START":
            require(key not in self._open, 500)
            self._open[key] = owner
        else:
            require(key in self._open and (owner is None or owner == self._open[key]), 500)
            if action == "END":
                del self._open[key]
        if family == "REASONING":
            return
        if family == "TOOL_CALL":
            self._tool(event, action)
            return
        message = self._by_id.get(ident)
        if action == "START" and message is None:
            message = {"id": ident, "role": event.get("role", "assistant"), "content": ""}
            for field in ("name", "subagentRunId"):
                if field in event:
                    message[field] = event[field]
            self._append(message)
        if message is not None:
            require(
                message["role"] != "activity"
                and (owner is None or owner == message.get("subagentRunId")),
                500,
            )
            if action == "START":
                self._open[key] = message.get("subagentRunId")
            if action == "CONTENT":
                message["content"] = message.get("content", "") + event["delta"]
            _metadata(message, event)

    def _tool(self, event: Event, action: str) -> None:
        ident = event["toolCallId"]
        if action == "START":
            parent = event.get("parentMessageId")
            message = self._by_id.get(parent)
            if ident in self._calls:
                message, call = self._calls[ident]
                call["function"]["name"] = event["toolCallName"]
                self._replace_args.add(ident)
            else:
                if not message or message["role"] != "assistant":
                    message = {
                        "role": "assistant",
                        "id": parent if parent and message is None else ident,
                    }
                    if "subagentRunId" in event:
                        message["subagentRunId"] = event["subagentRunId"]
                    self._append(message)
                call = {
                    "id": ident,
                    "type": "function",
                    "function": {"name": event["toolCallName"], "arguments": ""},
                }
                message.setdefault("toolCalls", []).append(call)
                self._calls[ident] = message, call
            require(
                "subagentRunId" not in event
                or event["subagentRunId"] == message.get("subagentRunId"),
                500,
            )
            self._open["TOOL_CALL", ident] = message.get("subagentRunId")
        else:
            _, call = self._calls[ident]
            if action == "ARGS":
                if ident in self._replace_args:
                    call["function"]["arguments"] = ""
                    self._replace_args.remove(ident)
                call["function"]["arguments"] += event["delta"]
        _metadata(call, event)

    def _result(self, event: Event) -> None:
        ident, mid = event["toolCallId"], event["messageId"]
        result = {"role": "tool", "id": mid, "toolCallId": ident, "content": event["content"]}
        if "subagentRunId" in event:
            result["subagentRunId"] = event["subagentRunId"]
        _metadata(result, event)
        previous = self._by_id.get(mid)
        if previous:
            require(previous.get("toolCallId") == ident, 500)
            previous.clear()
            previous.update(result)
        elif ident in self._calls:
            parent, _ = self._calls[ident]
            index = self.messages.index(parent) + 1
            while index < len(self.messages) and self.messages[index]["role"] == "tool":
                index += 1
            self.messages.insert(index, result)
            self._by_id[mid] = result
        else:
            self._append(result)

    def finish(self, reply: Event, ids: Event) -> Event:
        if self._text_id:
            self.emit({"type": "TEXT_MESSAGE_END", "messageId": self._text_id})
        self._flush_all()
        require(not (self._failed or self._open or self._steps or self._children), 500)
        outcome = self._outcome or reply.get("outcome", {"type": "success"})
        if self.cancelled.is_set():
            outcome = {"type": "cancelled"}
        if outcome["type"] == "interrupt":
            outcome = {"type": "interrupt", "interrupts": interrupts(outcome["interrupts"])}
        # Managed Agent cannot accept client tool results in the next run.
        if "pendingToolCallIds" in outcome:
            outcome = {k: v for k, v in outcome.items() if k != "pendingToolCallIds"}
        terminal = dict(type="RUN_FINISHED", outcome=outcome, **ids)
        if "result" in reply and outcome["type"] != "cancelled":
            require(len(encode(reply["result"])) <= 1024**2, 500)
            terminal["result"] = reply["result"]
        if "usage" in reply:
            terminal.update(usage_fields(reply["usage"]))
        check_event(terminal)
        require(len(encode(terminal)) <= min(self._budget, 1024**2), 500)
        self._finished = True
        return terminal

    def emit_text(self, delta: str) -> None:
        if self._text_id is None:
            self._text_id = str(uuid4())
            self.emit(
                {"type": "TEXT_MESSAGE_START", "messageId": self._text_id, "role": "assistant"}
            )
        self.emit({"type": "TEXT_MESSAGE_CONTENT", "messageId": self._text_id, "delta": delta})

    def call_tool(self, name: str, args: Any) -> str:
        """Emit tool call events. The Harness chooses and authorizes its own tools."""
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
        require(not self._finished, 500)
        self.checkpoint = self._record["checkpoint"] = deepcopy(value)
        self._save()

    def interrupt(self, interrupts: list[dict[str, Any]], checkpoint: Any = None) -> dict[str, Any]:
        if checkpoint is not None:
            require(len(encode(checkpoint)) <= 256 * 1024, 500)
            self.checkpoint = deepcopy(checkpoint)
        self._outcome = {"type": "interrupt", "interrupts": deepcopy(interrupts)}
        return {"outcome": self._outcome}
