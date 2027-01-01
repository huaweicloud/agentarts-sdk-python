"""Validation at the OpenAI Chat Completions adapter boundary.

Model-specific options are forwarded without projection. The adapter owns
model capabilities.
"""

from __future__ import annotations

from typing import Any

Row = dict[str, Any]
FINISH = ("stop", "tool_calls")


class InvalidParameter(ValueError):
    def __init__(self, field: str) -> None:
        self.field = field
        super().__init__("Invalid parameter: " + field)


def check(valid: object, field: str) -> None:
    if not valid:
        raise InvalidParameter(field)


def text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _function(value: Any, *, call: bool) -> bool:
    return (
        isinstance(value, dict)
        and text(value.get("name"))
        and (
            isinstance(value.get("arguments"), str)
            if call
            else isinstance(value.get("parameters", {}), dict)
        )
    )


def _tools(items: Any, *, calls: bool) -> bool:
    if not isinstance(items, list) or (not calls and len(items) > 128):
        return False
    for entry in items:
        if not isinstance(entry, dict) or (calls and not text(entry.get("id"))):
            return False
        if entry.get("type") == "function":
            if not _function(entry.get("function"), call=calls):
                return False
        elif entry.get("type") == "custom":
            custom = entry.get("custom")
            if (
                not isinstance(custom, dict)
                or not text(custom.get("name"))
                or (calls and not isinstance(custom.get("input"), str))
            ):
                return False
        else:
            return False
    return True


def _part(item: Any, path: str) -> None:
    check(isinstance(item, dict), path)
    kind = item.get("type")
    check(kind in ("text", "image_url", "input_audio", "file"), path + ".type")
    data = item.get(kind)
    field = path + "." + kind
    if kind == "text":
        check(isinstance(data, str), field)
        return
    check(isinstance(data, dict), field)
    if kind == "image_url":
        check(text(data.get("url")), field + ".url")
        check(data.get("detail", "auto") in ("auto", "low", "high", "original"), field + ".detail")
    elif kind == "input_audio":
        check(text(data.get("data")), field + ".data")
        check(data.get("format") in ("wav", "mp3"), field + ".format")
    else:
        for key in ("file_id", "filename", "file_data"):
            check(key not in data or isinstance(data[key], str), field + "." + key)
        check(text(data.get("file_id")) or text(data.get("file_data")), field)


EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def _named_tool(choice: Row) -> bool:
    kind = choice.get("type")
    if kind not in ("function", "custom"):
        return False
    spec = choice.get(kind)
    return isinstance(spec, dict) and text(spec.get("name"))


def _tool_choice(choice: Any) -> bool:
    if choice in ("none", "auto", "required"):
        return True
    if not isinstance(choice, dict):
        return False
    if choice.get("type") != "allowed_tools":
        return _named_tool(choice)
    specification = choice.get("allowed_tools")
    if not isinstance(specification, dict) or specification.get("mode") not in ("auto", "required"):
        return False
    tools = specification.get("tools")
    return isinstance(tools, list) and all(
        isinstance(tool, dict)
        and (tool.get("type") not in ("function", "custom") or _named_tool(tool))
        for tool in tools
    )


def validate(body: Row) -> None:
    check("query" not in body, "query")
    check("model" not in body or text(body["model"]), "model")
    check(body.get("reasoning_effort") in (*EFFORTS, None), "reasoning_effort")
    check(type(body.get("n", 1)) is int and body.get("n", 1) == 1, "n")
    messages = body.get("messages")
    check(isinstance(messages, list) and messages, "messages")
    for i, item in enumerate(messages):
        path = f"messages[{i}]"
        check(isinstance(item, dict), path)
        check(item.get("role") == "user", path + ".role")
        check("name" not in item or isinstance(item["name"], str), path + ".name")
        content = item.get("content")
        if not isinstance(content, str):
            check(isinstance(content, list) and content, path + ".content")
            for j, part in enumerate(content):
                _part(part, f"{path}.content[{j}]")
    check("agent_config" not in body, "agent_config")
    for key in ("stream", "store", "logprobs", "parallel_tool_calls"):
        if body.get(key) is not None:
            check(isinstance(body[key], bool), key)
    if "stream_options" in body:
        options = body["stream_options"]
        check(body.get("stream") and isinstance(options, dict), "stream_options")
        for k in ("include_usage", "include_obfuscation"):
            check(k not in options or isinstance(options[k], bool), "stream_options." + k)
    for key in ("max_tokens", "max_completion_tokens"):
        if body.get(key) is not None:
            check(type(body[key]) is int and 0 < body[key] <= 2147483647, key)
    for key, low, high in (
        ("temperature", 0, 2),
        ("top_p", 0, 1),
        ("frequency_penalty", -2, 2),
        ("presence_penalty", -2, 2),
    ):
        if body.get(key) is not None:
            check(type(body[key]) in (int, float) and low <= body[key] <= high, key)
    if body.get("tools") is not None:
        check(_tools(body["tools"], calls=False), "tools")
    if body.get("tool_choice") is not None:
        check(_tool_choice(body["tool_choice"]), "tool_choice")
    if body.get("response_format") is not None:
        fmt = body["response_format"]
        check(
            isinstance(fmt, dict) and fmt.get("type") in ("text", "json_object", "json_schema"),
            "response_format",
        )
        if fmt["type"] == "json_schema":
            check(
                isinstance(fmt.get("json_schema"), dict) and text(fmt["json_schema"].get("name")),
                "response_format.json_schema",
            )
    stop = body.get("stop")
    if stop is not None:
        check(
            isinstance(stop, str)
            or (
                isinstance(stop, list) and len(stop) <= 4 and all(isinstance(x, str) for x in stop)
            ),
            "stop",
        )


def _delta(delta: Any) -> bool:
    if not isinstance(delta, dict) or delta.get("role") not in (None, "assistant"):
        return False
    for k in ("content", "refusal"):
        if delta.get(k) is not None and not isinstance(delta[k], str):
            return False
    tools = delta.get("tool_calls")
    if tools is None:
        return True
    if not isinstance(tools, list):
        return False
    for tool in tools:
        if not isinstance(tool, dict) or type(tool.get("index")) is not int or tool["index"] < 0:
            return False
        if tool.get("type", "function") != "function" or not isinstance(tool.get("function"), dict):
            return False
        if "id" in tool and not text(tool["id"]):
            return False
        if any(
            not isinstance(tool["function"][key], str)
            for key in ("name", "arguments")
            if key in tool["function"]
        ):
            return False
    return True


class Completion:
    """Validate one candidate and keep the correlation fields stable across chunks."""

    def __init__(self, request: Row) -> None:
        self.stream = bool(request.get("stream"))
        self.include_usage = request.get("stream_options", {}).get("include_usage", False)
        self.finished = self.usage_seen = self.has_calls = False
        self.identity: tuple[str, int, str] | None = None

    def accept(self, row: Row) -> None:
        if not self._accept(row):
            raise ValueError("Malformed adapter response")

    def _accept(self, row: Row) -> bool:
        kind = "chat.completion.chunk" if self.stream else "chat.completion"
        if (
            not isinstance(row, dict)
            or row.get("object") != kind
            or not text(row.get("id"))
            or not text(row.get("model"))
            or type(row.get("created")) is not int
            or self.usage_seen
        ):
            return False
        identity = (row["id"], row["created"], row["model"])
        first = self.identity is None
        if first:
            self.identity = identity
        elif self.identity != identity:
            return False
        usage = row.get("usage")
        if usage is not None and (
            not isinstance(usage, dict)
            or not all(
                type(usage.get(k)) is int and usage[k] >= 0
                for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            )
        ):
            return False
        choices = row.get("choices")
        if choices == []:
            self.usage_seen = True
            return self.stream and self.finished and usage is not None
        if self.finished or not isinstance(choices, list) or len(choices) != 1:
            return False
        choice = choices[0]
        if (
            not isinstance(choice, dict)
            or type(choice.get("index")) is not int
            or choice["index"] != 0
            or "finish_reason" not in choice
        ):
            return False
        reason = choice["finish_reason"]
        if self.stream:
            delta = choice.get("delta")
            if (
                usage is not None
                or not _delta(delta)
                or (first and delta.get("role") != "assistant")
            ):
                return False
            self.has_calls |= bool(delta.get("tool_calls"))
            if reason is None:
                return True
        else:
            message = choice.get("message")
            if (
                not isinstance(message, dict)
                or message.get("role") != "assistant"
                or "content" not in message
            ):
                return False
            calls = message.get("tool_calls")
            if calls is not None and not _tools(calls, calls=True):
                return False
            self.has_calls = bool(calls)
            if not isinstance(message["content"], str) and not (
                self.has_calls and message["content"] is None
            ):
                return False
        self.finished = True
        return reason in FINISH and (reason == "tool_calls") == self.has_calls

    def end(self) -> None:
        if not self.finished or (self.include_usage and not self.usage_seen):
            raise ValueError("Incomplete adapter response")
