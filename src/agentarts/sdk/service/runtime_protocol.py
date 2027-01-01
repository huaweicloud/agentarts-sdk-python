"""Dedicated RuntimeClient operations. The generic invoke_agent parser remains unchanged."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from agentarts.sdk.runtime._openai_chat import Completion
    from agentarts.sdk.service.http_client import RequestResult

from agentarts.sdk.service.http_client import APIException, SignMode
from agentarts.sdk.utils.agui_input import attach_sequence
from agentarts.sdk.utils.protocol_wire import (
    RuntimeProtocolError,
    RuntimeStreamError,
    check_event,
    check_input,
    frames,
    playground,
    redact,
)


def _openai_answer(row: dict[str, Any], completion: Completion) -> dict[str, Any]:
    try:
        return completion.accept_wire(row)
    except ValueError:
        raise RuntimeProtocolError("Invalid OpenAI assistant response") from None


class ProtocolStream(AbstractContextManager, Iterator[dict[str, Any]]):
    """Closeable iterator. Use a with block if consumption may end early."""

    def __init__(
        self,
        result: RequestResult,
        run: tuple[str, str] | None,
        after: int,
        *,
        openai: bool = False,
        include_usage: bool = False,
        secrets: list[str] | None = None,
    ) -> None:
        self.result = result
        self.run = run
        self.sequence = after
        self.openai = openai
        self._completion: Completion | None = None
        if openai:
            from agentarts.sdk.runtime._openai_chat import Completion

            self._completion = Completion(
                {"stream": True, "stream_options": {"include_usage": include_usage}}
            )
        self.secrets = secrets or []
        self.frames = frames(result.iter_bytes(), openai=openai)
        self.closed = False
        self._agui_finished = False

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.result.close()

    def __next__(self) -> dict[str, Any]:
        if self.closed:
            raise StopIteration
        try:
            frame = next(self.frames)
            if frame.get("done"):
                if self._completion is not None:
                    try:
                        self._completion.end()
                    except ValueError:
                        raise RuntimeStreamError("Chat stream reached [DONE] before stop") from None
                self.close()
                raise StopIteration
            data = frame["data"]
            if self.run is None:
                if self._completion is None:
                    if frame["event"] == "chat.error":
                        frame["data"] = redact(data, self.secrets)
                    return frame
                if isinstance(data, dict) and "error" in data:
                    raise RuntimeStreamError("Chat completion failed")
                return _openai_answer(data, self._completion)
            check_event(data)
            kind = data["type"]
            if self._agui_finished and kind != "RUN_ERROR":
                raise RuntimeProtocolError("Unexpected event after RUN_FINISHED for this run")
            # A transport may open with RUN_ERROR, without an AgentArts replay cursor.
            raw = frame.get("id", str(self.sequence + 1) if kind == "RUN_ERROR" else "")
            if not re.fullmatch("[0-9]{1,19}", raw) or not self.sequence < int(raw) < 2**63:
                raise RuntimeProtocolError("Invalid AG-UI event sequence")
            if self.sequence == -1 and (raw != "0" or kind not in ("RUN_STARTED", "RUN_ERROR")):
                raise RuntimeProtocolError("Expected initial RUN_STARTED or RUN_ERROR")
            self.sequence = int(raw)
            if (
                kind in ("RUN_STARTED", "RUN_FINISHED")
                and (data.get("threadId"), data.get("runId")) != self.run
            ):
                msg = "Mismatched AG-UI thread or run"
                raise RuntimeProtocolError(msg)
            # AG-UI allows a late failure while flushing a completed run.
            if kind == "RUN_FINISHED":
                self._agui_finished = True
            elif kind == "RUN_ERROR":
                self.close()
            return {"id": self.sequence, "data": data}
        except StopIteration:
            if self.closed or self._agui_finished or (self.run is None and not self.openai):
                self.close()
                raise
            self.close()
            msg = (
                "AG-UI stream ended before a terminal event"
                if self.run
                else "Chat stream ended before [DONE]"
            )
            raise RuntimeStreamError(msg) from None
        except (RuntimeProtocolError, RuntimeStreamError):
            self.close()
            raise
        except Exception:
            self.close()
            msg = "Runtime stream interrupted"
            raise RuntimeStreamError(msg) from None


class RuntimeProtocols:
    """Protocol operations sharing RuntimeClient's configured data-plane transport."""

    if TYPE_CHECKING:
        _data_base: str
        _access_token: str | None
        _sign_mode: SignMode
        _timeout: float

        def _data(self, method: str, path: str, **kwargs: Any) -> RequestResult: ...

    def invoke_agui(
        self, agent_name: str, session_id: str, body: dict, **options: Any
    ) -> ProtocolStream:
        """Yield AG-UI envelopes with integer id and JSON data, including terminal errors."""
        return cast(
            "ProtocolStream", self._protocol(agent_name, session_id, "ag-ui", body, **options)
        )

    def stop_agui(self, agent_name: str, session_id: str, body: dict, **options: Any) -> None:
        """Stop a run by threadId and runId. A successful response is empty."""
        self._protocol(agent_name, session_id, "stop", body, **options)

    def invoke_chat(
        self, agent_name: str, session_id: str, body: dict, **options: Any
    ) -> ProtocolStream:
        """Start a turn or submit an answer to a pending question."""
        return cast(
            "ProtocolStream",
            self._protocol(agent_name, session_id, "completions", body, **options),
        )

    def invoke_chat_playground(
        self, agent_name: str, session_id: str, body: dict, **options: Any
    ) -> ProtocolStream:
        """Apply configuration to one Playground turn."""
        return cast(
            "ProtocolStream",
            self._protocol(agent_name, session_id, "playground", body, **options),
        )

    def invoke_chat_interrupt(
        self, agent_name: str, session_id: str, body: dict | None = None, **options: Any
    ) -> dict:
        """Control the active turn. An omitted body requests cancellation."""
        return cast(
            "dict[str, Any]", self._protocol(agent_name, session_id, "interrupt", body, **options)
        )

    def show_chat_history(
        self, agent_name: str, session_id: str, *, page_idx: int | None = None, **options: Any
    ) -> ProtocolStream:
        """Read a page including the history.message status frame."""
        if page_idx is not None and (type(page_idx) is not int or not 1 <= page_idx <= 10000):
            msg = "Invalid page_idx"
            raise ValueError(msg)
        return cast(
            "ProtocolStream",
            self._protocol(agent_name, session_id, "history", None, page_idx=page_idx, **options),
        )

    def invoke_openai_chat(
        self, agent_name: str, session_id: str, body: dict, **options: Any
    ) -> ProtocolStream | dict:
        """Return a completion or a closeable iterator of OpenAI chunks."""
        return cast(
            "ProtocolStream | dict",
            self._protocol(agent_name, session_id, "openai", body, **options),
        )

    def _protocol(
        self,
        agent_name: str,
        session: str,
        op: str,
        body: dict[str, Any] | None,
        *,
        user_id: str | None = None,
        channel_id: str | None = None,
        bearer_token: str | None = None,
        timeout: float | None = None,
        endpoint: str | None = None,
        page_idx: int | None = None,
    ) -> ProtocolStream | dict[str, Any] | None:
        from agentarts.sdk.runtime.model import SESSION_HEADER, USER_ID_HEADER

        if not isinstance(agent_name, str) or not re.fullmatch(
            "[a-z][a-z0-9-]{0,46}[a-z0-9]", agent_name
        ):
            msg = "Invalid agent name"
            raise ValueError(msg)
        if not isinstance(session, str) or not re.fullmatch("[A-Za-z0-9_-]{1,64}", session):
            msg = "Invalid session ID"
            raise ValueError(msg)
        if not self._data_base:
            msg = "Missing data endpoint"
            raise ValueError(msg)
        stream = op not in ("interrupt", "stop", "openai") or (
            isinstance(body, dict) and op == "openai" and body.get("stream") is True
        )
        headers = {"Accept": "text/event-stream" if stream else "application/json"}
        headers[SESSION_HEADER] = session
        if channel_id is not None:
            if (
                op not in ("ag-ui", "stop")
                or not isinstance(channel_id, str)
                or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,64}", channel_id)
            ):
                raise ValueError("Invalid AG-UI channel")
            headers["X-Channel-Id"] = channel_id
        if user_id is not None:
            if not isinstance(user_id, str) or not re.fullmatch("[A-Za-z0-9_-]{1,128}", user_id):
                msg = "Invalid user ID"
                raise ValueError(msg)
            headers[USER_ID_HEADER] = user_id
        token = self._access_token if bearer_token is None else bearer_token
        if self._sign_mode == SignMode.V11_HMAC_SHA256:
            if token or self._access_token:
                msg = "Conflicting IAM and Bearer credentials"
                raise ValueError(msg)
        elif token:
            headers["Authorization"] = f"Bearer {token}"
        else:
            msg = "Missing Bearer credentials"
            raise ValueError(msg)
        if body is not None or op not in ("history", "interrupt"):
            if not isinstance(body, dict):
                msg = "Expected a JSON request object"
                raise ValueError(msg)
            headers["Content-Type"] = "application/json"
        run = None
        include_usage = False
        after = -1
        params: dict[str, Any] = {}
        if op == "history" and page_idx is not None:
            params["page_idx"] = page_idx
        if endpoint is not None:
            params["endpoint"] = endpoint
        path = f"/v1/chat/{op}"
        secrets = [token] if token else []
        if op in ("ag-ui", "stop"):
            assert body is not None
            thread = body.get("threadId")
            if (
                not isinstance(thread, str)
                or thread != session
                or not isinstance(body.get("runId"), str)
                or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,128}", body["runId"])
            ):
                raise ValueError("AG-UI threadId must match session_id and runId is required")
            path = "/ag-ui/agent"
            if op == "stop":
                path += "/stop"
            else:
                check_input(body.copy())
                run = thread, body["runId"]
                cursor = attach_sequence(body)
                if cursor is not None:
                    after = cursor
        elif op == "openai":
            from agentarts.sdk.runtime._openai_chat import Completion, validate

            path = "/openai/v1/chat/completions"
            assert body is not None
            body = validate(body)
            include_usage = body.get("stream_options", {}).get("include_usage", False)
        elif (
            op == "interrupt"
            and body is not None
            and body.get("intent", "cancel") not in ("cancel", "supplement", "pause", "resume")
        ):
            raise ValueError("Invalid interrupt intent")
        data = (
            json.dumps(body, allow_nan=False, separators=(",", ":")).encode()
            if body is not None
            else None
        )
        if op == "playground":
            assert data is not None
            secrets.extend(playground(json.loads(data)))
        if timeout is None:
            timeout = self._timeout if op in ("history", "interrupt", "stop") else 900
        result = self._data(
            "GET" if op == "history" else "POST",
            f"/agents/{agent_name}/invocations{path}",
            headers=headers,
            params=params,
            data=data,
            timeout=timeout,
        )
        try:
            if not result.success:
                err = result.data if isinstance(result.data, dict) else {}
                nested_error = err.get("error")
                nested = nested_error if isinstance(nested_error, dict) else {}
                code = err.get(
                    "error_code", nested.get("code", err.get("code", result.status_code))
                )
                msg = (
                    err.get("error_msg")
                    or nested.get("message")
                    or result.error
                    or "Request failed"
                )
                raise APIException(
                    result.status_code, redact(str(code), secrets), redact(str(msg), secrets)
                )
            if stream:
                media = next(
                    (v for k, v in result.headers.items() if k.lower() == "content-type"), ""
                )
                if (
                    not result.streaming
                    or media.partition(";")[0].strip().lower() != "text/event-stream"
                ):
                    reason = "Expected text/event-stream"
                    raise RuntimeProtocolError(reason)
                return ProtocolStream(
                    result,
                    run,
                    after,
                    openai=op == "openai",
                    include_usage=include_usage,
                    secrets=secrets,
                )
            if op == "stop":
                if result.status_code != 204:
                    raise RuntimeProtocolError("Expected HTTP 204")
                result.close()
                return None
            response = result.data
            if result.streaming or not isinstance(response, dict):
                raise RuntimeProtocolError("Unexpected response object")
            if op == "interrupt":
                if type(response.get("ok")) is not bool or not isinstance(
                    response.get("request_id"), str
                ):
                    raise RuntimeProtocolError("Invalid interrupt response")
            elif op == "openai":
                assert body is not None
                response = _openai_answer(response, Completion(body))
            result.close()
            return response
        except Exception:
            result.close()
            raise
