"""Normalize AG-UI protocol objects without touching user-owned JSON subtrees."""

from __future__ import annotations

import re
from typing import Any

_MISSING = object()
_ROOT = (
    "threadId runId protocolVersion parentRunId state messages tools context forwardedProps resume"
)
_BASE = "id role subagentRunId metadata "
_COMMON = _BASE + "name encryptedValue content"
_ROLES = {
    "user": _COMMON,
    "assistant": _COMMON + " toolCalls",
    "developer": _COMMON,
    "system": _COMMON,
    "reasoning": _BASE + "content encryptedValue",
    "activity": _BASE + "content activityType",
    "tool": _BASE + "content toolCallId error encryptedValue",
}
_SOURCES = {
    "url": "type value mimeType",
    "data": "type value mimeType",
    "file": "type value mimeType provider",
}


class AguiInputError(ValueError):
    """Only fixed diagnostics and known field paths may be exposed to callers."""

    def __init__(
        self,
        detail: list[dict[str, Any]],
        code: str = "INVALID_INPUT",
        message: str = "Invalid AG-UI input",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


def _kind(value: Any) -> str:
    if value is _MISSING:
        return "undefined"
    if value is None:
        return "null"
    return {str: "string", bool: "boolean", list: "array", dict: "object"}.get(
        type(value), "number"
    )


class _Parser:
    def __init__(self, *, managed: bool = False) -> None:
        self.managed = managed
        self.errors: list[dict[str, Any]] = []

    def issue(
        self, path: list[Any], code: str = "invalid_value", message: str = "Invalid input"
    ) -> None:
        if len(self.errors) < 8:
            self.errors.append({"path": path[:8], "code": code, "message": message[:200]})

    def expect(self, value: Any, path: list[Any], kind: str) -> bool:
        actual = _kind(value)
        if actual == kind:
            return True
        self.issue(path, "invalid_type", f"Invalid input: expected {kind}, received {actual}")
        return False

    def obj(
        self, raw: Any, path: list[Any], keys: str, required: str = "", optional: str = ""
    ) -> dict[str, Any]:
        if not self.expect(raw, path, "object"):
            return {}
        result = {k: raw[k] for k in keys.split() if k in raw}
        for name in required.split():
            self.expect(result.get(name, _MISSING), [*path, name], "string")
        for name in optional.split():
            if name in result:
                self.expect(result[name], [*path, name], "string")
        if (
            "metadata" in result
            and "text" not in keys.split()
            and "source" not in keys.split()
            and not isinstance(result["metadata"], dict)
        ):
            self.issue([*path, "metadata"], "custom")
        return result

    def items(self, raw: Any, path: list[Any]) -> list[Any]:
        return raw if self.expect(raw, path, "array") else []

    def parts(self, parts: list[Any], path: list[Any]) -> list[dict[str, Any]]:
        output = []
        for i, raw in enumerate(parts):
            at = [*path, i]
            if not isinstance(raw, dict) or not isinstance(raw.get("type"), str):
                self.issue(at, "invalid_union")
                continue
            if raw["type"] == "text":
                part = self.obj(raw, at, "type text id metadata", "text", "id")
            elif raw["type"] in ("image", "audio", "video", "document"):
                part = self.obj(raw, at, "type source id metadata", "", "id")
                source = raw.get("source")
                if not isinstance(source, dict) or not isinstance(source.get("type"), str):
                    self.issue([*at, "source"], "invalid_union")
                    continue
                kind = source["type"]
                if kind not in _SOURCES or (self.managed and kind == "file"):
                    self.issue([*at, "source", "type"])
                    continue
                part["source"] = self.obj(
                    source,
                    [*at, "source"],
                    _SOURCES[kind],
                    "value mimeType" if kind == "data" and not self.managed else "value",
                    "mimeType provider",
                )
            else:
                self.issue([*at, "type"])
                continue
            output.append(part)
        return output

    def messages(self, raw: Any) -> list[dict[str, Any]]:
        result = []
        for i, item in enumerate(self.items(raw, ["messages"])):
            path = ["messages", i]
            if not isinstance(item, dict) or not isinstance(item.get("role"), str):
                self.issue(path, "invalid_union")
                continue
            role = item["role"]
            if role not in _ROLES or (self.managed and role != "user"):
                self.issue([*path, "role"])
                continue
            msg = self.obj(
                item, path, _ROLES[role], "id", "name subagentRunId encryptedValue error"
            )
            content = msg.get("content", _MISSING)
            if role in ("user", "tool"):
                if isinstance(content, list):
                    msg["content"] = self.parts(content, [*path, "content"])
                elif not isinstance(content, str):
                    self.issue([*path, "content"], "invalid_union")
                if role == "tool":
                    self.expect(msg.get("toolCallId", _MISSING), [*path, "toolCallId"], "string")
            elif role == "activity":
                self.expect(msg.get("activityType", _MISSING), [*path, "activityType"], "string")
                self.expect(content, [*path, "content"], "object")
            elif role != "assistant" or "content" in msg:
                self.expect(content, [*path, "content"], "string")
            if "toolCalls" in msg:
                calls = []
                for j, entry in enumerate(self.items(msg["toolCalls"], [*path, "toolCalls"])):
                    at = [*path, "toolCalls", j]
                    call = self.obj(
                        entry,
                        at,
                        "id type function encryptedValue metadata",
                        "id",
                        "encryptedValue",
                    )
                    if call.get("type") != "function":
                        self.issue([*at, "type"])
                    call["function"] = self.obj(
                        call.get("function", _MISSING),
                        [*at, "function"],
                        "name arguments",
                        "name arguments",
                    )
                    calls.append(call)
                msg["toolCalls"] = calls
            result.append(msg)
        return result


def attach_sequence(body: dict[str, Any]) -> int | None:
    """Return the last delivered AG-UI event id, or None for a new run."""
    props = body.get("forwardedProps", {})
    ext = props.get("agentarts", {}) if isinstance(props, dict) else None
    if isinstance(ext, dict) and "attach" not in ext:
        return None
    attach = ext.get("attach") if isinstance(ext, dict) else None
    after = attach.get("afterSequence") if isinstance(attach, dict) else None
    if (
        type(after) is not int
        or not 0 <= after < 2**63
        or body.get("messages") != []
        or body.get("resume")
    ):
        raise AguiInputError([], "INVALID_ATTACH")
    return after


def valid_agui_id(field: str, value: Any) -> bool:
    """Apply the same identifier bounds to run requests and events."""
    if not isinstance(value, str):
        return False
    if field == "threadId":
        return re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None
    if field == "runId":
        return re.fullmatch(r"[^\x00-\x1f\x7f]{1,128}", value) is not None
    return 1 <= len(value) <= 128


def check_input(body: dict[str, Any]) -> None:
    """Validate a run, replacing only the top-level request after successful parsing."""
    p = _Parser(managed=True)
    for field in ("state", "forwardedProps"):
        p.expect(body.get(field, _MISSING), [field], "object")
    if "context" not in body:
        p.issue(["context"])
    # Keep tools and protocolVersion opaque. Only the Harness interprets them.
    clean = p.obj(body, [], _ROOT, "threadId runId", "parentRunId")
    for k in ("threadId", "runId", "parentRunId"):
        if isinstance(clean.get(k), str) and not valid_agui_id(k, clean[k]):
            p.issue([k])
    clean["messages"] = p.messages(clean.get("messages", _MISSING))
    for field, keys, required in (
        ("context", "description value", "description value"),
        ("resume", "interruptId status payload metadata", "interruptId status"),
    ):
        if field == "resume" and field not in clean:
            continue
        entries = []
        for i, item in enumerate(p.items(clean.get(field, []), [field])):
            obj = p.obj(item, [field, i], keys, required)
            if field == "resume":
                ident = obj.get("interruptId")
                if isinstance(ident, str) and not valid_agui_id("interruptId", ident):
                    p.issue([field, i, "interruptId"])
                if obj.get("status") not in ("resolved", "cancelled"):
                    p.issue([field, i, "status"])
            entries.append(obj)
        clean[field] = entries
    if p.errors:
        raise AguiInputError(p.errors)
    after = attach_sequence(clean)
    if after is None and not clean["messages"] and not clean.get("resume"):
        raise AguiInputError([])
    body.clear()
    body.update(clean)


def is_tool_content(value: Any) -> bool:
    """Recognize text or a complete ContentPart array without projecting away extensions."""
    if isinstance(value, str):
        return True
    if not isinstance(value, list) or len(value) > 1000:
        return False
    parser = _Parser()
    parts = parser.parts(value, ["content"])
    if parser.errors:
        return False
    return all(
        ("id" not in part or 1 <= len(part["id"]) <= 128)
        and isinstance(part.get("metadata", {}), dict)
        and len(part.get("text", "")) <= 1048576
        for part in parts
    )


def check_messages(messages: Any) -> list[dict[str, Any]]:
    """Validate a provider page. Do not silently drop unknown message roles."""
    parser = _Parser()
    result = parser.messages(messages)
    if parser.errors or len(result) != len(messages):
        raise AguiInputError(parser.errors)
    return result
