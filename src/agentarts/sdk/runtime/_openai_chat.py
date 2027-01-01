"""Validation at the OpenAI Chat Completions adapter boundary.

Model-specific options are forwarded without projection. The adapter owns
model capabilities.
"""

from __future__ import annotations

from typing import Any

Row = dict[str, Any]
CLIENT_TOOL_PARAMS = ("tools", "tool_choice", "parallel_tool_calls", "functions", "function_call")


class InvalidParameter(ValueError):
    def __init__(self, field: str) -> None:
        self.field = field
        super().__init__("Invalid parameter: " + field)


def check(valid: object, field: str) -> None:
    if not valid:
        raise InvalidParameter(field)


def text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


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


EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def validate(body: Row) -> Row:
    """Validate and normalize the request without mutating caller-owned fields."""
    for key in CLIENT_TOOL_PARAMS:
        check(key not in body, key)
    check("query" not in body, "query")
    check("model" not in body or text(body["model"]), "model")
    check(body.get("reasoning_effort") in (*EFFORTS, None), "reasoning_effort")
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
    if body.get("stream") is not None:
        check(isinstance(body["stream"], bool), "stream")
    if "stream_options" in body:
        options = body["stream_options"]
        check(body.get("stream") and isinstance(options, dict), "stream_options")
        if "include_usage" in options:
            check(isinstance(options["include_usage"], bool), "stream_options.include_usage")
    if "reasoning_effort" in body and body["reasoning_effort"] is None:
        body = body.copy()
        del body["reasoning_effort"]
    return body


def answer_only(row: Row, *, stream: bool) -> Row:
    """Keep tool execution inside the Harness, including on intermediate chunks."""
    choices = row["choices"]
    if stream and choices == []:
        return row
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ValueError("Expected a single answer")
    choice = choices[0]
    key = "delta" if stream else "message"
    answer = choice.get(key)
    if not isinstance(answer, dict):
        raise ValueError("Invalid assistant response")
    reason = choice.get("finish_reason")
    if reason != "stop" and not (stream and "finish_reason" in choice and reason is None):
        raise ValueError("Invalid finish_reason")
    if any(answer.get(k) is not None for k in ("tool_calls", "function_call")):
        raise ValueError("The Harness must execute tools internally")
    # Provider serializers may include unset fields; never mutate their objects.
    public = {k: answer[k] for k in ("role", "content") if k in answer}
    return {**row, "choices": [{**choice, key: public}]}


_TOKEN_DETAILS = {
    "completion_tokens_details": (
        "accepted_prediction_tokens",
        "audio_tokens",
        "reasoning_tokens",
        "text_tokens",
        "rejected_prediction_tokens",
    ),
    "prompt_tokens_details": (
        "audio_tokens",
        "cached_tokens",
        "text_tokens",
        "image_tokens",
        "cache_write_tokens",
    ),
}


class Completion:
    """Validate one candidate and keep the correlation fields stable across chunks."""

    def __init__(self, request: Row) -> None:
        self.stream = bool(request.get("stream"))
        self.include_usage = request.get("stream_options", {}).get("include_usage", False)
        self.finished = self.usage_seen = False
        self.identity: tuple[str, int, str] | None = None

    def accept(self, row: Row) -> Row:
        if not isinstance(row, dict) or "choices" not in row:
            raise ValueError("Malformed adapter response")
        public = answer_only(row, stream=self.stream)
        if not self._accept(public):
            raise ValueError("Malformed adapter response")
        # Non-streaming usage is optional but not nullable. Keep the provider row intact.
        if not self.stream and public.get("usage") is None:
            public.pop("usage", None)
        return public

    def accept_wire(self, row: Row) -> Row:
        """Validate the public response without normalizing malformed wire data."""
        public = self.accept(row)
        if not -(2**63) <= row["created"] < 2**63:
            raise ValueError("Invalid creation timestamp")
        # Only message and delta are closed objects. Preserve extensions elsewhere.
        if row["choices"]:
            key = "delta" if self.stream else "message"
            if row["choices"][0][key].keys() != public["choices"][0][key].keys():
                raise ValueError("Unexpected assistant fields")
        if "usage" in row:
            usage = row["usage"]
            if self.stream and not self.include_usage:
                raise ValueError("Unrequested streaming usage")
            if usage is None:
                if not self.stream:
                    raise ValueError("Expected usage object")
            else:
                for key, fields in _TOKEN_DETAILS.items():
                    details = usage.get(key, {})
                    if not isinstance(details, dict) or any(
                        type(details[k]) is not int for k in fields if k in details
                    ):
                        raise ValueError("Invalid token details")
        return row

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
        if self.finished:
            return False
        choice = choices[0]
        if type(choice.get("index")) is not int or choice["index"] != 0:
            return False
        if self.stream:
            delta = choice["delta"]
            if usage is not None or delta.get("role", "assistant") != "assistant":
                return False
            if first and "role" not in delta:
                return False
            if delta.get("content") is not None and not isinstance(delta["content"], str):
                return False
            if choice["finish_reason"] is None:
                return True
        else:
            message = choice["message"]
            if message.get("role") != "assistant" or not isinstance(message.get("content"), str):
                return False
        self.finished = True
        return True

    def end(self) -> None:
        # A stop frame is mandatory. Usage is optional even when requested.
        if not self.finished:
            raise ValueError("Incomplete adapter response")
