"""AG-UI and Managed Chat wire helpers. No network access or framework dependencies."""

from __future__ import annotations

import codecs
import json
import re
from typing import TYPE_CHECKING, Any, NoReturn
from urllib.parse import unquote_plus, urlsplit

from .agui_input import check_input as check_input  # noqa: PLC0414 - public wire API
from .agui_input import check_messages, valid_agui_id

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

CREDENTIAL = re.compile(
    r"accesskeyid|awsaccesskeyid|signature|token|security-?token|x-(?:obs|amz)-(?:signature|credential|security-token)",
    re.I,
)
SIGNING = re.compile(
    r"access[-_]?key(?:[-_]?id)?|secret[-_]?key|ak|sk|authorization|credential|password|api[-_]?key|"
    r"(?:access|security|auth|session)[-_]?token|expires|x-(?:obs|amz)-(?:algorithm|date|expires|signedheaders)",
    re.I,
)


def playground(body: dict[str, Any]) -> list[str]:
    if not isinstance(body.get("query"), str) or not body["query"]:
        msg = "Missing Playground query"
        raise ValueError(msg)
    tools = body.get("tools")
    if {"memory", "project_dir", "model"} & body.keys() or (
        isinstance(tools, dict) and "mcp" in tools
    ):
        msg = "Obsolete Playground configuration"
        raise ValueError(msg)
    secrets = set()
    for group in ("plugins", "skills"):
        if not isinstance(body.get(group, []), list):
            msg = "Invalid Playground configuration"
            raise ValueError(msg)
        for item in body.get(group, []):
            if not isinstance(item, dict) or (
                group == "skills"
                and ({"skill_id", "skill_name", "description", "version"} & item.keys())
            ):
                msg = "Obsolete Playground configuration"
                raise ValueError(msg)
            archive = item if group == "plugins" else item.get("obs")
            url = archive.get("obs_url") if isinstance(archive, dict) else None
            if not isinstance(url, str) or not url:
                msg = "Invalid archive URL"
                raise ValueError(msg)
            secrets.add(url)
            if group == "plugins":
                parsed = urlsplit(url)
                if (
                    not url.startswith("https://")
                    or len(url) > 16383
                    or not parsed.hostname
                    or parsed.username is not None
                    or "#" in url
                    or "\\" in url
                ):
                    msg = "Expected an unsigned HTTPS plugin URL"
                    raise ValueError(msg)
                _ = parsed.port
            for pair in url.partition("?")[2].partition("#")[0].split("&"):
                name, _, value = pair.partition("=")
                name = unquote_plus(name)
                if group == "plugins" and (CREDENTIAL.fullmatch(name) or SIGNING.fullmatch(name)):
                    msg = "Signed plugin URL"
                    raise ValueError(msg)
                if value and CREDENTIAL.fullmatch(name):
                    secrets.update((value, unquote_plus(value)))
    return sorted(secrets, key=len, reverse=True)


def redact(value: Any, secrets: list[str], root: bool = True) -> Any:
    if not secrets:
        return value
    if isinstance(value, str):
        fragments = [value]
        for secret in secrets:
            if secret in value:
                fragments = [part for chunk in fragments for part in chunk.split(secret)]
        return "[REDACTED]".join(fragments)
    if isinstance(value, list):
        return [redact(x, secrets, False) for x in value]
    if isinstance(value, dict):
        output = {}
        for key, item in value.items():
            if root and key in {"request_id", "session_id", "event_type"} and isinstance(item, str):
                output[key] = item
            else:
                output[key if root and key == "error" else redact(key, secrets)] = redact(
                    item, secrets, False
                )
        return output
    return value


class RuntimeProtocolError(ValueError):
    pass


class RuntimeStreamError(IOError):
    pass


def lines(chunks: Iterable[bytes]) -> Iterator[str]:
    decode = codecs.getincrementaldecoder("utf-8-sig")().decode
    partial, cr = [], False
    for chunk in chunks:
        text = decode(chunk)
        if not text:
            continue
        start = int(cr and text.startswith("\n"))
        cr = text.endswith("\r")
        offset = start
        for match in re.finditer(r"\r\n|[\r\n]", text[start:]):
            # Offsets in this slice are relative to its original start.
            end = offset + match.start()
            partial.append(text[start:end])
            yield "".join(partial)
            partial = []
            start = offset + match.end()
        if start < len(text):
            partial.append(text[start:])
    partial.append(decode(b"", final=True))
    if any(partial):
        yield "".join(partial)
    yield ""


def _invalid_number(_: str) -> NoReturn:
    msg = "Invalid number"
    raise ValueError(msg)


def frames(chunks: Iterable[bytes], *, openai: bool = False) -> Iterator[dict[str, Any]]:
    frame: dict[str, str] = {}
    data: list[str] = []
    for line in lines(chunks):
        if not line:
            if data:
                if openai and data == ["[DONE]"]:
                    yield {"done": True}
                    return
                try:
                    payload = json.loads("\n".join(data), parse_constant=_invalid_number)
                except ValueError:
                    msg = "Invalid JSON in SSE data"
                    raise RuntimeProtocolError(msg) from None
                yield {**frame, "event": frame.get("event") or "message", "data": payload}
            frame, data = {}, []
            continue
        key, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if key == "data":
            data.append(value)
        elif key == "event" or (key == "id" and "\0" not in value):
            frame[key] = value


_FIELDS = {
    "RUN_ERROR": "message",
    "RUN_STARTED": "threadId runId",
    "RUN_FINISHED": "threadId runId",
    "TEXT_MESSAGE_START": "messageId",
    "TEXT_MESSAGE_END": "messageId",
    "TEXT_MESSAGE_CONTENT": "messageId delta",
    "TEXT_MESSAGE_CHUNK": "",
    "TOOL_CALL_START": "toolCallId toolCallName",
    "TOOL_CALL_ARGS": "toolCallId delta",
    "TOOL_CALL_END": "toolCallId",
    "TOOL_CALL_CHUNK": "",
    "TOOL_CALL_RESULT": "messageId toolCallId",
    "STATE_SNAPSHOT": "",
    "STATE_DELTA": "",
    "MESSAGES_SNAPSHOT": "",
    "STEP_STARTED": "stepName",
    "STEP_FINISHED": "stepName",
    "CUSTOM": "name",
    "RAW": "",
    "REASONING_START": "messageId",
    "REASONING_END": "messageId",
    "REASONING_MESSAGE_START": "messageId role",
    "REASONING_MESSAGE_END": "messageId",
    "REASONING_MESSAGE_CONTENT": "messageId delta",
    "REASONING_MESSAGE_CHUNK": "",
    "REASONING_ENCRYPTED_VALUE": "entityId subtype encryptedValue",
    "ACTIVITY_SNAPSHOT": "messageId activityType",
    "ACTIVITY_DELTA": "messageId activityType",
    "SUBAGENT_STARTED": "subagentRunId name",
    "SUBAGENT_FINISHED": "subagentRunId",
    "SUBAGENT_ERROR": "subagentRunId message",
}
_COUNTS = (
    "inputTokens",
    "outputTokens",
    "totalTokens",
    "reasoningTokens",
    "cachedInputTokens",
    "cacheWriteInputTokens",
)


def _usage_valid(usage: Any) -> bool:
    return isinstance(usage, list) and all(
        isinstance(item, dict)
        and all(isinstance(item.get(k, ""), str) for k in ("model", "provider"))
        and all(
            type(item.get(k, 0)) is int and 0 <= item[k] <= 9007199254740991
            for k in _COUNTS
            if k in item
        )
        for item in usage
    )


def _valid_interrupt(item: Any) -> bool:
    return (
        isinstance(item, dict)
        and valid_agui_id("interruptId", item.get("id"))
        and isinstance(item.get("reason"), str)
        and all(
            isinstance(item[k], str)
            for k in ("subagentRunId", "message", "toolCallId", "expiresAt")
            if k in item
        )
        and all(isinstance(item[k], dict) for k in ("responseSchema", "metadata") if k in item)
    )


def check_event(data: Any) -> None:
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("type"), str)
        or data["type"] not in _FIELDS
    ):
        raise RuntimeProtocolError("Invalid AG-UI event")
    kind = data["type"]
    if any(not isinstance(data.get(k), str) for k in _FIELDS[kind].split()):
        raise RuntimeProtocolError("Invalid AG-UI event fields")
    if kind in ("RUN_STARTED", "RUN_FINISHED") and any(
        not valid_agui_id(k, data[k]) for k in ("threadId", "runId", "parentRunId") if k in data
    ):
        raise RuntimeProtocolError("Invalid AG-UI run identifier")
    if any(
        k in data and not isinstance(data[k], str)
        for k in (
            "subagentRunId",
            "parentRunId",
            "protocolVersion",
            "parentMessageId",
            "parentSubagentRunId",
            "parentToolCallId",
        )
    ):
        raise RuntimeProtocolError("Invalid AG-UI identifier")
    if kind == "RUN_ERROR" and "code" in data and not isinstance(data["code"], str):
        raise RuntimeProtocolError("Invalid RUN_ERROR code")
    if kind.endswith("_CHUNK") and any(
        k in data and not isinstance(data[k], str)
        for k in ("messageId", "delta", "toolCallId", "toolCallName", "name")
    ):
        raise RuntimeProtocolError("Invalid AG-UI chunk")
    if (
        (kind == "CUSTOM" and "value" not in data)
        or (kind == "RAW" and "event" not in data)
        or (kind == "STATE_DELTA" and not isinstance(data.get("delta"), list))
        or (kind == "STATE_SNAPSHOT" and "snapshot" not in data)
        or (kind == "ACTIVITY_SNAPSHOT" and not isinstance(data.get("content"), dict))
        or (kind == "ACTIVITY_DELTA" and not isinstance(data.get("patch"), list))
        or (kind == "TOOL_CALL_RESULT" and not isinstance(data.get("content"), (str, list)))
        or (kind == "REASONING_MESSAGE_START" and data.get("role") != "reasoning")
        or (
            kind == "REASONING_ENCRYPTED_VALUE"
            and data.get("subtype") not in ("message", "tool-call")
        )
        or (
            kind in ("TEXT_MESSAGE_START", "TEXT_MESSAGE_CHUNK")
            and data.get("role", "assistant") not in ("developer", "system", "assistant", "user")
        )
        or ("usage" in data and not _usage_valid(data["usage"]))
        or ("metadata" in data and not isinstance(data["metadata"], dict))
        or ("timestamp" in data and type(data["timestamp"]) is not int)
    ):
        raise RuntimeProtocolError("Invalid AG-UI event payload")
    if kind == "MESSAGES_SNAPSHOT":
        try:
            check_messages(data.get("messages"))
        except ValueError:
            raise RuntimeProtocolError("Invalid AG-UI messages") from None
    if kind == "RUN_FINISHED" and "outcome" in data:
        outcome = data["outcome"]
        if not isinstance(outcome, dict) or outcome.get("type") not in (
            "success",
            "cancelled",
            "interrupt",
        ):
            raise RuntimeProtocolError("Invalid AG-UI run outcome")
        if outcome["type"] == "interrupt" and (
            not isinstance(outcome.get("interrupts"), list)
            or not outcome["interrupts"]
            or not all(_valid_interrupt(item) for item in outcome["interrupts"])
        ):
            raise RuntimeProtocolError("Invalid AG-UI interrupts")
