"""Verify the three wire contracts can be mounted independently."""

from starlette.testclient import TestClient

from agentarts.sdk.runtime import (
    AgentArtsRuntimeApp,
    mount_agui_agent,
    mount_managed_chat_http,
    mount_openai_chat_http,
)


def identify(request):
    return ("tenant", "user")


class ManagedChat:
    async def start_chat(self, body, ctx):
        yield {
            "event": "chat.final",
            "data": {
                "request_id": ctx.request_id,
                "session_id": ctx.session_id,
                "content": "legacy " + body["query"],
            },
        }

    def answer_question(self, body, ctx):
        raise AssertionError("Unexpected approval response")

    def read_history(self, page, ctx):
        return {"messages": [], "total_pages": 1}

    def interrupt(self, body, ctx):
        return {"ok": True, "request_id": ctx.request_id}


class OpenAI:
    def start_chat(self, body, ctx):
        return {
            "id": ctx.request_id,
            "created": 123,
            "model": body["model"],
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "openai"},
                    "finish_reason": "stop",
                },
            ],
        }


def test_chat_routes_keep_separate_contracts():
    app = AgentArtsRuntimeApp()
    mount_managed_chat_http(app, ManagedChat(), authenticate=identify)
    mount_openai_chat_http(app, OpenAI(), authenticate=identify, bound_model="fixture")
    headers = {"Authorization": "Bearer test", "X-Hw-AgentArts-Session-Id": "thread"}
    with TestClient(app, headers=headers) as client:
        response = client.post("/v1/chat/completions", json={"query": "hello"})
        assert response.status_code == 200
        assert "event: chat.final" in response.text
        assert "legacy hello" in response.text
        response = client.post(
            "/openai/v1/chat/completions",
            json={"model": "fixture", "messages": [{"role": "user", "content": "hello"}]},
        )
        assert response.status_code == 200
        assert response.json()["object"] == "chat.completion"
        assert response.json()["choices"][0]["message"]["content"] == "openai"
        assert client.post("/openai/v1/chat/playground", json={}).status_code == 404


def test_agui_requires_agentarts_session_header():
    app = AgentArtsRuntimeApp()

    async def execute(body, ctx):
        ctx.emit_text("ok")

    mount_agui_agent(app, execute=execute, authenticate=identify)
    body = {
        "threadId": "thread",
        "runId": "run",
        "state": {},
        "tools": [],
        "context": [],
        "forwardedProps": {},
        "messages": [{"id": "m", "role": "user", "content": "hi"}],
    }
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        response = client.post(
            "/ag-ui/agent", json=body, headers={"X-AgentCore-Session-ID": "thread"}
        )
        assert response.status_code == 400
        response = client.post(
            "/ag-ui/agent", json=body, headers={"X-Hw-AgentArts-Session-Id": "thread"}
        )
        assert response.status_code == 200
        assert '"type":"RUN_FINISHED"' in response.text
        response = client.post("/ag-ui/agent/stop", json={"threadId": "thread", "runId": "run"})
        assert response.status_code == 400
        assert (
            client.post(
                "/ag-ui/agent/stop", json=body, headers={"X-Hw-Agentarts-Session-Id": "thread"}
            ).status_code
            == 204
        )
