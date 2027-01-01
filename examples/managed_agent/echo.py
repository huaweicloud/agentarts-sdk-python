"""Local protocol example. Replace EchoHarness and authentication in your image."""

from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict
from uuid import uuid4

from agentarts.sdk.runtime import (
    AgentArtsRuntimeApp,
    OpenAIChatError,
    ProtocolFailure,
    mount_managed_agent,
)


class EchoHarness:
    """In-memory fixture, with no network, model, or tool execution."""

    def __init__(self):
        self.history = defaultdict(list)

    async def start_chat(self, body, ctx):
        text = body["query"]
        if text == "/ask":
            yield {
                "event": "chat.ask_user_question",
                "data": {
                    "request_id": ctx.request_id,
                    "source": "permission_interrupt",
                    "questions": [
                        {"question": "Continue?", "options": [{"label": "yes"}, {"label": "no"}]}
                    ],
                },
            }
            return
        messages = self.history[ctx.principal, ctx.session_id]
        messages.append({"role": "user", "content": text})
        for start in range(0, len(text), 2048):
            if ctx.cancelled.is_set():
                return
            yield {"event": "chat.delta", "data": {"content": text[start : start + 2048]}}
        messages.append({"role": "assistant", "content": text, "event_type": "chat.final"})
        yield {"event": "chat.final", "data": {"is_complete": True}}

    async def answer_question(self, body, ctx):
        approved = body["status"] == "answered" and body["answers"][0]["selected_options"] == [
            "yes"
        ]
        yield {"event": "chat.final", "data": {"content": "approved" if approved else "declined"}}

    async def start_playground(self, body, ctx, headers):
        # Configuration is scoped to this turn and never persisted.
        text = body.get("system_prompt", "") + body["query"]
        for start in range(0, len(text), 2048):
            yield {"event": "chat.delta", "data": {"content": text[start : start + 2048]}}
        yield {"event": "chat.final", "data": {}}

    def interrupt(self, body, ctx):
        # Echo completes immediately. A real Harness signals its active task here.
        return {
            "ok": False,
            "request_id": ctx.request_id,
            "data": {
                "result": {
                    "event_type": "chat.interrupt_result",
                    "intent": body["intent"],
                    "success": False,
                    "message": "No active task",
                }
            },
        }

    def read_history(self, page, ctx):
        messages = self.history[ctx.principal, ctx.session_id]
        size = page["page_size"]
        offset = (page["page_idx"] - 1) * size
        return {
            "messages": messages[offset : offset + size],
            "total_pages": max(1, (len(messages) + size - 1) // size),
        }

    def openai_chat(self, body, ctx):
        for i, message in enumerate(body["messages"]):
            if not isinstance(message["content"], str):
                raise OpenAIChatError(400, "text_only", param=f"messages[{i}].content")
        for field in body:
            if field not in ("messages", "model", "stream", "stream_options", "n"):
                raise OpenAIChatError(400, "unsupported_parameter", param=field)
        text = " ".join(m["content"] for m in body["messages"])
        base = {"id": ctx.request_id, "model": "echo", "created": int(time.time())}
        # The local echo tokenizer splits on whitespace. Use provider totals in production.
        count = len(text.split())
        usage = {"prompt_tokens": count, "completion_tokens": count, "total_tokens": 2 * count}
        if not body.get("stream"):
            return {
                **base,
                "object": "chat.completion",
                "usage": usage,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "stop",
                    }
                ],
            }

        async def chunks():
            chunk = {**base, "object": "chat.completion.chunk"}
            for delta, reason in [
                ({"role": "assistant"}, None),
                ({"content": text}, None),
                ({}, "stop"),
            ]:
                yield {**chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
            if body.get("stream_options", {}).get("include_usage"):
                yield {**chunk, "choices": [], "usage": usage}

        return chunks()

    def run_agui(self, body, ctx):
        if ctx.resume:
            answer = ctx.resume[0]
            if answer["status"] == "cancelled":
                decision = "cancelled"
            elif type(answer.get("payload")) is bool:
                decision = "approved" if answer["payload"] else "declined"
            else:
                # Keep the question pending if the answer violates responseSchema.
                return ctx.interrupt([ctx.checkpoint["question"]], ctx.checkpoint)
            return {"result": {"action": ctx.checkpoint["action"], "decision": decision}}
        if len(body["messages"]) == 1 and body["messages"][0]["content"] == "/approve-demo":
            question = {
                "id": str(uuid4()),
                "reason": "approval",
                "message": "Approve demo?",
                "responseSchema": {"type": "boolean"},
            }
            return ctx.interrupt([question], {"action": "demo", "question": question})
        for message in body["messages"]:
            content = message["content"]
            if isinstance(content, str):
                ctx.emit_text(content)
            else:
                for part in content:
                    ctx.emit_text(
                        part["text"] if part["type"] == "text" else "[" + part["type"] + "]"
                    )
        return None


def create_app(token: str) -> AgentArtsRuntimeApp:
    if not token:
        raise ValueError("Set DEMO_TOKEN for the local example")

    def authenticate(request):
        value = request.headers.get("authorization", "")
        if not hmac.compare_digest(value.encode(), f"Bearer {token}".encode()):
            raise ProtocolFailure(401, "UNAUTHENTICATED")
        return ("local", "demo")

    app = AgentArtsRuntimeApp()
    mount_managed_agent(
        app, EchoHarness(), authenticate=authenticate, bound_model="echo", reasoning_efforts=()
    )
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(os.environ.get("DEMO_TOKEN", "")), host="127.0.0.1", port=8080)
