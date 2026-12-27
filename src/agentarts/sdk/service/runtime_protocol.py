"""Dedicated RuntimeClient operations. The generic invoke_agent parser remains unchanged."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from agentarts.sdk.service.http_client import RequestResult

from agentarts.sdk.service.http_client import APIException, SignMode
from agentarts.sdk.utils.protocol_wire import (
    RuntimeProtocolError,
    RuntimeStreamError,
    check_event,
    check_input,
    frames,
    playground,
    redact,
)


class ProtocolStream(AbstractContextManager, Iterator[dict[str, Any]]):
    """Closeable iterator. Use a with block if consumption may end early."""

    def __init__(
        self, result: RequestResult, run: tuple[str, str] | None, secrets: list[str]
    ) -> None:
        self.result = result
        self.run = run
        self.secrets = secrets
        self.frames = frames(result.iter_bytes())
        self.closed = False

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
            data = frame["data"]
            if self.run is None:
                if frame["event"] == "chat.error":
                    frame["data"] = redact(data, self.secrets)
                return frame
            check_event(data)
            kind = data["type"]
            if (
                kind in ("RUN_STARTED", "RUN_FINISHED")
                and (data.get("threadId"), data.get("runId")) != self.run
            ):
                msg = "Mismatched AG-UI thread or run"
                raise RuntimeProtocolError(msg)
            if kind == "RUN_ERROR" and not isinstance(data.get("message"), str):
                msg = "Invalid RUN_ERROR"
                raise RuntimeProtocolError(msg)
            if kind in ("RUN_FINISHED", "RUN_ERROR"):
                self.close()
            return cast("dict[str, Any]", data)
        except StopIteration:
            self.close()
            if self.run:
                msg = "AG-UI stream ended before a terminal event"
                raise RuntimeStreamError(msg) from None
            raise
        except RuntimeProtocolError:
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
        self, runtime_name: str, session_id: str, body: dict, **options: Any
    ) -> ProtocolStream:
        """Send a RunAgentInput. RUN_ERROR is delivered as the last event."""
        return cast(
            "ProtocolStream", self._protocol(runtime_name, session_id, "ag-ui", body, **options)
        )

    def invoke_chat(
        self, runtime_name: str, session_id: str, body: dict, **options: Any
    ) -> ProtocolStream:
        """Start a turn or submit an answer to a pending question."""
        return cast(
            "ProtocolStream",
            self._protocol(runtime_name, session_id, "completions", body, **options),
        )

    def invoke_chat_playground(
        self, runtime_name: str, session_id: str, body: dict, **options: Any
    ) -> ProtocolStream:
        """Apply configuration to one Playground turn."""
        return cast(
            "ProtocolStream",
            self._protocol(runtime_name, session_id, "playground", body, **options),
        )

    def invoke_chat_interrupt(
        self, runtime_name: str, session_id: str, body: dict | None = None, **options: Any
    ) -> dict:
        """Control the active turn. An omitted body requests cancellation."""
        return cast(
            "dict[str, Any]", self._protocol(runtime_name, session_id, "interrupt", body, **options)
        )

    def show_chat_history(
        self, runtime_name: str, session_id: str, *, page_idx: int | None = None, **options: Any
    ) -> ProtocolStream:
        """Read a page including the history.message status frame."""
        if page_idx is not None and (type(page_idx) is not int or not 1 <= page_idx <= 10000):
            msg = "Invalid page_idx"
            raise ValueError(msg)
        return cast(
            "ProtocolStream",
            self._protocol(runtime_name, session_id, "history", None, page_idx=page_idx, **options),
        )

    def _protocol(
        self,
        runtime: str,
        session: str,
        op: str,
        body: dict[str, Any] | None,
        *,
        user_id: str | None = None,
        bearer_token: str | None = None,
        timeout: float | None = None,
        endpoint: str | None = None,
        page_idx: int | None = None,
    ) -> ProtocolStream | dict[str, Any]:
        from agentarts.sdk.runtime.model import SESSION_HEADER, USER_ID_HEADER

        if not isinstance(runtime, str) or not re.fullmatch(
            "[a-z][a-z0-9-]{0,46}[a-z0-9]", runtime
        ):
            msg = "Invalid runtime name"
            raise ValueError(msg)
        if not isinstance(session, str) or not re.fullmatch("[A-Za-z0-9_-]{1,64}", session):
            msg = "Invalid session ID"
            raise ValueError(msg)
        if not self._data_base:
            msg = "Missing data endpoint"
            raise ValueError(msg)
        stream = op != "interrupt"
        headers = {
            SESSION_HEADER: session,
            "Accept": "text/event-stream" if stream else "application/json",
        }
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
        secrets: list[str] = []
        if op == "ag-ui":
            assert body is not None
            body = dict(body)
            if body.get("protocolVersion") is None:
                body["protocolVersion"] = "1.0"
            check_input(body)
            run = body["threadId"], body["runId"]
        data = (
            json.dumps(body, allow_nan=False, separators=(",", ":")).encode()
            if body is not None
            else None
        )
        if op == "playground":
            assert data is not None
            secrets = playground(json.loads(data))
        params: dict[str, Any] = {}
        if op == "ag-ui" and endpoint is not None:
            params["endpoint"] = endpoint
        if op == "history" and page_idx is not None:
            params["page_idx"] = page_idx
        if timeout is None:
            timeout = self._timeout if op in ("history", "interrupt") else 900
        path = "/ag-ui" if run else f"/v1/chat/{op}"
        result = self._data(
            "GET" if op == "history" else "POST",
            f"/runtimes/{runtime}/invocations{path}",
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
                return ProtocolStream(result, run, secrets)
            response = result.data
            if (
                result.streaming
                or not isinstance(response, dict)
                or type(response.get("ok")) is not bool
                or not isinstance(response.get("request_id"), str)
            ):
                reason = "Invalid interrupt response"
                raise RuntimeProtocolError(reason)
            result.close()
            return response
        except Exception:
            result.close()
            raise
