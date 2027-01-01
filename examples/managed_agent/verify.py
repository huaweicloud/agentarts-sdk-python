"""Run the seven routes locally. Optionally check the path inventory against api.yaml."""

from __future__ import annotations

import argparse
import secrets
import socket
import threading
import time
from pathlib import Path

import uvicorn
import yaml
from echo import create_app
from starlette.applications import Starlette
from starlette.routing import Mount

from agentarts.sdk.runtime._openai_chat import Completion, validate
from agentarts.sdk.runtime.protocols import validate_chat, validate_playground
from agentarts.sdk.service import RuntimeClient
from agentarts.sdk.utils.protocol_wire import check_event, check_input, frames, playground

PREFIX = "/agents/demo/invocations"


def verify(url, token, calls):
    client = RuntimeClient(data_endpoint=url, control_endpoint=url, access_token=token)
    session = "session"
    name = "demo"
    with client.invoke_chat(name, session, {"query": "hello"}) as stream:
        rows = list(stream)
        assert [f["event"] for f in rows] == ["chat.delta", "chat.final"]
        assert rows[0]["data"]["content"] == "hello"
    with client.invoke_chat_playground(
        name, session, {"query": "hi", "system_prompt": "test-"}
    ) as stream:
        assert next(stream)["data"]["content"] == "test-hi"
    assert not client.invoke_chat_interrupt(name, session)["ok"]
    with client.show_chat_history(name, session, page_idx=1) as stream:
        page = list(stream)
        assert len(page) == 3
        assert page[-1]["data"]["status"] == "done"
    with client.invoke_chat(name, session, {"query": "/ask"}) as stream:
        question = next(stream)["data"]
    answer = {
        "request_id": question["request_id"],
        "source": question["source"],
        "status": "answered",
        "answers": [{"selected_options": ["yes"]}],
    }
    with client.invoke_chat(name, session, answer) as stream:
        assert next(stream)["data"]["content"] == "approved"
    body = {"messages": [{"role": "user", "content": "hello"}]}
    result = client.invoke_openai_chat(name, session, body)
    assert result["choices"][0]["message"]["content"] == "hello"
    with client.invoke_openai_chat(
        name, session, {**body, "stream": True, "stream_options": {"include_usage": True}}
    ) as stream:
        chunks = list(stream)
        assert chunks[-1]["choices"] == []
        assert chunks[-1]["usage"]["total_tokens"] == 2
    ids = {"threadId": session, "runId": "one"}
    run = {
        **ids,
        "state": {},
        "context": [],
        "forwardedProps": {},
        "messages": [{"id": "1", **body["messages"][0]}],
    }
    with client.invoke_agui(name, session, run, channel_id="web") as stream:
        events = list(stream)
        assert events[0]["id"] == 0
        assert events[-1]["data"]["type"] == "RUN_FINISHED"
    for _ in range(2):
        assert client.stop_agui(name, session, ids) is None
    verify_agui_resume(client, name, run)
    assert len(calls) == 7
    for method, path in sorted(calls):
        print("PASS", method, path)


def verify_agui_resume(client, name, run):
    for expected, payload in (("approved", True), ("declined", False), ("cancelled", None)):
        session = "approval-" + expected
        start = {
            **run,
            "threadId": session,
            "runId": "ask",
            "messages": [{"id": "request", "role": "user", "content": "/approve-demo"}],
        }
        with client.invoke_agui(name, session, start) as stream:
            outcome = list(stream)[-1]["data"]["outcome"]
        assert outcome["type"] == "interrupt"
        answer = {"interruptId": outcome["interrupts"][0]["id"], "status": "cancelled"}
        if payload is not None:
            answer.update(status="resolved", payload=payload)
        resume = {**start, "runId": "answer", "messages": [], "resume": [answer]}
        with client.invoke_agui(name, session, resume) as stream:
            rows = list(stream)
        assert rows[0]["id"] == 0
        assert rows[0]["data"]["runId"] == "answer"
        terminal = rows[-1]["data"]
        assert terminal["type"] == "RUN_FINISHED"
        assert terminal["outcome"]["type"] == "success"
        assert terminal["result"] == {"decision": expected, "action": "demo"}
        print("PASS AG-UI resume", expected)


def verify_openai(url, token):
    import openai

    with openai.OpenAI(
        base_url=url + PREFIX + "/openai/v1",
        api_key=token,
        default_headers={"X-Hw-Agentarts-Session-Id": "session"},
        max_retries=0,
        timeout=5,
    ) as client:
        create = client.chat.completions.create
        messages = [{"role": "user", "content": "hello"}]
        assert create(model="agentarts", messages=messages).choices[0].message.content == "hello"
        for flag in (False, True):
            stream = create(
                model="agentarts",
                messages=messages,
                stream=True,
                stream_options={"include_usage": flag},
            )
            rows = list(stream)
            if flag:
                usage = rows.pop()
                assert not usage.choices
                assert usage.usage.total_tokens == 2
            assert len(rows) == 3
            assert rows[-1].choices[0].finish_reason == "stop"
            assert all(row.usage is None for row in rows)
    print("PASS openai", openai.__version__, "JSON and stream with/without usage")


def check_examples(spec):
    """Exercise SDK parsers on the supplied examples without invoking tools or models."""
    requests = responses = 0
    for path, methods in spec["paths"].items():
        op = methods.get("post")
        if not op or op.get("deprecated"):
            continue
        payload = op["requestBody"]["content"]["application/json"]
        for sample in payload.get("examples", {}).values():
            body = sample["value"]
            if path.endswith("/v1/chat/playground"):
                validate_playground(body)
                playground(body)
            elif "/openai/" in path:
                validate(body)
            elif path.endswith("/ag-ui/agent"):
                check_input(body.copy())
            elif path.endswith("/v1/chat/completions"):
                validate_chat(body)
            else:
                continue
            requests += 1
        if "/openai/" in path:
            content = op["responses"]["200"]["content"]
            for sample in content["application/json"]["examples"].values():
                Completion({}).accept_wire(sample["value"])
                responses += 1
            for name, sample in content["text/event-stream"]["examples"].items():
                rows = list(frames([sample["value"].encode()], openai=True))
                request = payload.get("examples", {}).get(name, {}).get("value", {"stream": True})
                completion = Completion(request)
                for row in rows[:-1]:
                    chunk = row["data"]
                    completion.accept_wire(chunk)
                    if completion.include_usage and chunk["choices"]:
                        assert chunk["usage"] is None, name
                if rows[-1].get("done"):
                    completion.end()
                else:
                    assert {"message", "type"} <= rows[-1]["data"]["error"].keys()
                responses += 1
        elif path.endswith("/ag-ui/agent"):
            sse = op["responses"]["200"]["content"]["text/event-stream"]
            samples = sse.get("examples") or {"start": {"value": sse["example"]}}
            for name, sample in samples.items():
                events = list(frames([sample["value"].encode()]))
                start, end = events[0]["data"], events[-1]["data"]
                assert start["type"] == "RUN_STARTED"
                if name in payload.get("examples", {}):
                    request = payload["examples"][name]["value"]
                    for key in ("threadId", "runId"):
                        assert start[key] == request[key]
                        if end["type"] == "RUN_FINISHED":
                            assert end[key] == start[key]
                assert end["type"] in ("RUN_FINISHED", "RUN_ERROR")
                for index, row in enumerate(events):
                    assert int(row["id"]) == index
                    check_event(row["data"])
                if end.get("outcome", {}).get("type") == "interrupt":
                    pending = {item["id"] for item in end["outcome"]["interrupts"]}
                    resume = payload["examples"]["resume"]["value"]
                    assert resume["threadId"] == end["threadId"]
                    assert resume["runId"] != end["runId"]
                    assert {item["interruptId"] for item in resume["resume"]} == pending
                responses += 1
    print("PASS YAML examples", requests, "requests", responses, "responses")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", type=Path)
    parser.add_argument("--openai", action="store_true")
    args = parser.parse_args()
    token = secrets.token_hex(16)
    app = create_app(token)
    gateway = Starlette(routes=[Mount(PREFIX, app=app)], lifespan=app.router.lifespan_context)
    calls = set()

    async def local(scope, receive, send):
        if scope["type"] == "http":
            calls.add((scope["method"], scope["path"]))
        await gateway(scope, receive, send)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(local, log_level="error", ws="none", lifespan="on"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Local gateway failed to start")
                time.sleep(0.01)
            verify(url, token, calls)
            if args.spec:
                spec = yaml.safe_load(args.spec.read_text(encoding="utf-8"))
                expected = {
                    (method.upper(), path.replace("{agent_name}", "demo"))
                    for path, ops in spec["paths"].items()
                    for method, op in ops.items()
                    if method in ("get", "post", "delete", "patch", "put")
                    and not op.get("deprecated")
                }
                assert calls == expected, calls.symmetric_difference(expected)
                print("PASS non-deprecated methods and paths", len(expected))
                check_examples(spec)
            if args.openai:
                verify_openai(url, token)
        finally:
            server.should_exit = True
            worker.join(5)


if __name__ == "__main__":
    main()
