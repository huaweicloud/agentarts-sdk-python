"""AG-UI and Managed Chat wire helpers. No network access or framework dependencies."""

from __future__ import annotations

import codecs
import json
import re
from typing import TYPE_CHECKING, Any, NoReturn
from urllib.parse import unquote_plus, urlsplit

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


def check_input(body: dict[str, Any]) -> None:
    if (
        not all(isinstance(body.get(k), str) and body[k] for k in ("threadId", "runId"))
        or not all(isinstance(body.get(k), list) for k in ("messages", "tools", "context"))
        or not isinstance(body.get("protocolVersion", "1.0"), str)
    ):
        msg = "Invalid AG-UI input"
        raise ValueError(msg)
    for m in body["messages"]:
        if (
            not isinstance(m, dict)
            or not isinstance(m.get("id"), str)
            or m.get("role")
            not in ("user", "assistant", "system", "developer", "tool", "activity", "reasoning")
        ):
            msg = "Invalid AG-UI message"
            raise ValueError(msg)
    for t in body["tools"]:
        if not isinstance(t, dict) or not isinstance(t.get("name"), str):
            msg = "Invalid AG-UI tool"
            raise ValueError(msg)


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


def frames(chunks: Iterable[bytes]) -> Iterator[dict[str, Any]]:
    frame: dict[str, str] = {}
    data: list[str] = []
    for line in lines(chunks):
        if not line:
            if data:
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


def check_event(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("type"), str) or not data["type"]:
        msg = "Invalid AG-UI event"
        raise RuntimeProtocolError(msg)
    fields = {
        "RUN_ERROR": ("message",),
        "RUN_STARTED": ("threadId", "runId"),
        "RUN_FINISHED": ("threadId", "runId"),
        "TEXT_MESSAGE_START": ("messageId",),
        "TEXT_MESSAGE_CONTENT": ("messageId", "delta"),
        "TEXT_MESSAGE_END": ("messageId",),
        "TOOL_CALL_START": ("toolCallId", "toolCallName"),
        "TOOL_CALL_ARGS": ("toolCallId", "delta"),
        "TOOL_CALL_END": ("toolCallId",),
        "TOOL_CALL_RESULT": ("messageId", "toolCallId"),
        "STEP_STARTED": ("stepName",),
        "STEP_FINISHED": ("stepName",),
        "CUSTOM": ("name",),
    }
    kind = data["type"]
    if any(not isinstance(data.get(field), str) for field in fields.get(kind, ())):
        msg = "Invalid AG-UI event fields"
        raise RuntimeProtocolError(msg)
    if (
        (kind == "STATE_DELTA" and not isinstance(data.get("delta"), list))
        or (kind == "MESSAGES_SNAPSHOT" and not isinstance(data.get("messages"), list))
        or (kind == "STATE_SNAPSHOT" and "snapshot" not in data)
    ):
        msg = "Invalid AG-UI snapshot or delta"
        raise RuntimeProtocolError(msg)
