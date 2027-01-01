"""Mount one custom-image Harness on the seven Managed Agent routes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from .agui import AguiAgent, mount_agui_agent
from .openai_chat import OpenAIChatRegistration, mount_openai_chat_http
from .protocols import ManagedChatRegistration, mount_managed_chat_http

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, Awaitable, Callable, Collection, Mapping

    from starlette.requests import Request

    from .agui import AgentContext
    from .app import AgentArtsRuntimeApp
    from .openai_chat import OpenAIChatExecution
    from .protocols import ChatExecution, Context

    Row = dict[str, Any]
    Turn = AsyncIterable[Row] | ChatExecution
    Completion = Row | AsyncIterable[Row] | OpenAIChatExecution


class ManagedAgentHarness(Protocol):
    """Structural interface for custom images. Implement these callbacks without subclassing."""

    def start_chat(self, body: Row, ctx: Context, /) -> Turn | Awaitable[Turn]: ...

    def start_playground(
        self, body: Row, ctx: Context, headers: Mapping[str, str], /
    ) -> Turn | Awaitable[Turn]: ...

    def answer_question(self, body: Row, ctx: Context, /) -> Turn | Awaitable[Turn]: ...

    def read_history(self, page: Row, ctx: Context, /) -> Row | Awaitable[Row]: ...

    def interrupt(self, body: Row, ctx: Context, /) -> Row | Awaitable[Row]: ...

    def openai_chat(self, body: Row, ctx: Context, /) -> Completion | Awaitable[Completion]: ...

    def run_agui(self, body: Row, ctx: AgentContext, /) -> Row | Awaitable[Row | None] | None: ...


@dataclass(frozen=True)
class ManagedAgentRegistration:
    """The three protocol registrations for one application."""

    chat: ManagedChatRegistration
    openai: OpenAIChatRegistration
    agui: AguiAgent

    async def dispose(self) -> None:
        await asyncio.gather(self.chat.dispose(), self.openai.dispose(), self.agui.unmount())


@dataclass
class _OpenAIAdapter:
    start_chat: Callable[[dict[str, Any], Context], Any]


def mount_managed_agent(
    app: AgentArtsRuntimeApp,
    harness: ManagedAgentHarness,
    *,
    authenticate: Callable[[Request], Any],
    trusted_gateway: bool = False,
    bound_model: str | None = None,
    reasoning_efforts: Collection[str] | None = None,
) -> ManagedAgentRegistration:
    """Register a Harness before starting the server.

    Managed Chat uses start_chat, start_playground, answer_question, interrupt
    and read_history. openai_chat returns a completion or an async chunk stream.
    run_agui receives the validated run and an AgentContext. The gateway strips
    /agents/{agent_name}/invocations before forwarding to this application.

    Without bound_model only the agentarts alias or an omitted model is valid.
    When reasoning_efforts is None the Harness must reject unsupported settings
    with OpenAIChatError(400, param="reasoning_effort").
    """
    for name in (
        "start_chat",
        "start_playground",
        "answer_question",
        "read_history",
        "interrupt",
        "openai_chat",
        "run_agui",
    ):
        if not callable(getattr(harness, name, None)):
            raise ValueError("Missing Harness callback: " + name)
    paths = {"/v1/chat/" + op for op in ("completions", "interrupt", "playground", "history")}
    paths.update({"/ag-ui/agent", "/ag-ui/agent/stop", "/openai/v1/chat/completions"})
    if any(getattr(route, "path", None) in paths for route in app.routes):
        raise ValueError("Managed Agent route already mounted")
    openai = mount_openai_chat_http(
        app,
        _OpenAIAdapter(harness.openai_chat),
        authenticate=authenticate,
        trusted_gateway=trusted_gateway,
        bound_model=bound_model,
        reasoning_efforts=reasoning_efforts,
    )
    chat = mount_managed_chat_http(
        app, harness, authenticate=authenticate, trusted_gateway=trusted_gateway
    )
    agui = mount_agui_agent(
        app, execute=harness.run_agui, authenticate=authenticate, trusted_gateway=trusted_gateway
    )
    return ManagedAgentRegistration(chat, openai, agui)
