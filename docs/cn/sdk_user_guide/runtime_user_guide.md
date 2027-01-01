# Runtime SDK 用户指南

## 概述

AgentArts Runtime SDK 提供了将 Agent 封装为 HTTP/WebSocket 服务的能力。通过 `AgentArtsRuntimeApp` 类，您可以快速构建一个符合华为云 AgentArts 控制面标准的 Agent 服务。

### 核心组件

| 组件 | 说明 |
|------|------|
| `AgentArtsRuntimeApp` | ASGI 应用程序，提供 HTTP/WebSocket 服务端点 |
| `RequestContext` | 请求上下文数据模型，包含 session_id、request_id 等信息 |
| `AgentArtsRuntimeContext` | 全局上下文管理器，基于 contextvars 实现，支持异步安全访问 |

### 服务端点

| 端点 | 方法 | 说明 |
|------|------|------|
| `/invocations` | POST | Agent 调用入口 |
| `/ping` | GET | 健康检查端点 |
| `/ws` | WebSocket | 双向流式通信端点 |

## 环境要求

- Python 3.10+
- 支持 ASGI 服务器（uvicorn、hypercorn 等）

### 环境变量配置

Runtime SDK 依赖以下环境变量：

| 环境变量 | 说明 | 必填 |
|----------|------|------|
| `HUAWEICLOUD_SDK_AK` | 华为云 Access Key | 是（部署到华为云时） |
| `HUAWEICLOUD_SDK_SK` | 华为云 Secret Key | 是（部署到华为云时） |
| `HUAWEICLOUD_SDK_REGION` | 华为云区域 | 是（部署到华为云时） |
| `AGENTARTS_RUNTIME_DATA_ENDPOINT` | Runtime 数据面端点 | 否（自定义端点时） |

> **Note:** 更多环境变量配置请参考 [环境变量配置指南](environment_variables.md)。

### 框架版本要求

使用可选框架依赖时，请确保满足以下最低版本要求：

| 框架 | 最低版本 | 安装命令 |
|------|----------|----------|
| LangGraph | 1.0.0 | `pip install agentarts-sdk[langgraph]` |
| LangChain | 0.1.0 | `pip install agentarts-sdk[langchain]` |
| langchain-core | 0.1.0 | 随 langgraph/langchain 自动安装 |

> **注意：** LangGraph 1.0+ 引入了新的 Checkpoint 格式，包含必需字段（`step`、`pending_sends`、`parents`）。SDK 的集成模块兼容 LangGraph 1.0 及以上版本。

## 快速开始

### 基本示例

```python
from agentarts.sdk import AgentArtsRuntimeApp, RequestContext

app = AgentArtsRuntimeApp()


@app.entrypoint
async def handler(payload: dict, context: RequestContext = None) -> dict:
    """Agent 入口函数"""
    message = payload.get("message", "")
    return {"response": f"Received: {message}"}


if __name__ == "__main__":
    app.run()
```

### 启动服务

```bash
# 使用 agentarts CLI
agentarts dev

# 或直接运行
python agent.py

# 或使用 uvicorn
uvicorn agent:app --host 0.0.0.0 --port 8080
```

## AgentArtsRuntimeApp 类

### 初始化参数

```python
app = AgentArtsRuntimeApp(
    debug=False,           # 调试模式
    lifespan=None,         # 生命周期管理
    middleware=None,       # 中间件列表
    protocol="http",       # 协议类型: "http" 或 "https"
    max_concurrency=15,    # 最大并发请求数
)
```

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `debug` | `bool` | `False` | 调试模式 |
| `lifespan` | `Lifespan` | `None` | 生命周期管理 |
| `middleware` | `Sequence[Middleware]` | `None` | 中间件列表 |
| `protocol` | `"http"` \| `"https"` | `"http"` | 协议类型 |
| `max_concurrency` | `int` | `15` | 最大并发请求数，超出返回 503 错误 |

### run() 方法

启动 ASGI 服务器：

```python
app.run(host="0.0.0.0", port=8080)
```

参数说明：
- `host`: 绑定地址，默认在 Docker 环境中为 `0.0.0.0`，本地为 `127.0.0.1`
- `port`: 绑定端口，默认 `8080`
- `**kwargs`: 传递给 uvicorn 的其他参数

## 装饰器

### @app.entrypoint

注册 Agent 主入口函数，处理 `/invocations` 端点的请求。

#### 基本用法

```python
@app.entrypoint
def handler(payload: dict) -> dict:
    """同步处理函数"""
    return {"result": payload["message"].upper()}


@app.entrypoint
async def async_handler(payload: dict) -> dict:
    """异步处理函数"""
    result = await some_async_operation(payload)
    return result
```

#### 使用请求上下文

```python
@app.entrypoint
async def handler(payload: dict, context: RequestContext = None) -> dict:
    """带上下文的处理函数"""
    session_id = context.session_id if context else None
    request_id = context.request_id if context else None
    
    return {
        "response": "OK",
        "session_id": session_id,
        "request_id": request_id,
    }
```

#### 流式响应

返回生成器以实现流式输出（SSE 格式）：

```python
@app.entrypoint
async def streaming_handler(payload: dict) -> AsyncGenerator:
    """流式响应处理函数"""
    message = payload.get("message", "")
    
    for char in message:
        await asyncio.sleep(0.1)
        yield {"chunk": char}


@app.entrypoint
def sync_streaming_handler(payload: dict) -> Generator:
    """同步流式响应"""
    for i in range(10):
        yield {"count": i}
```

### @app.ping

注册健康检查处理函数，处理 `/ping` 端点的请求。

```python
from agentarts.sdk.runtime.model import PingStatus


@app.ping
def health_check() -> PingStatus:
    """自定义健康检查"""
    if is_healthy():
        return PingStatus.HEALTHY
    else:
        return PingStatus.UNHEALTHY
```

#### PingStatus 状态值

| 状态 | 说明 |
|------|------|
| `INITING` | 进程已启动、`/ping` 可应答，但 Agent 仍在初始化（如加载模型/数据），暂不接受调用 |
| `HEALTHY` | 服务健康，无正在执行的任务 |
| `HEALTHY_BUSY` | 服务健康，有任务正在执行 |
| `UNHEALTHY` | 服务不健康 |

#### 初始化阶段上报 Init

进程已启动但 Agent 尚未就绪时（例如启动后需要加载模型），可在自定义 `@app.ping` 中返回
`INITING`，加载完成后再返回 `HEALTHY`，控制面将据此等待而不会提前路由流量：

```python
_ready = False  # 后台加载完成后置为 True


@app.ping
def health_check() -> PingStatus:
    return PingStatus.HEALTHY if _ready else PingStatus.INITING
```

> 注意：自定义 ping 处理函数抛出异常或返回无法识别的状态值时，`/ping` 会返回
> `UNHEALTHY`（fail-safe），而不会静默回退为 `HEALTHY`。

#### 强制设置状态

```python
# 设置维护模式
app.force_ping_status(PingStatus.UNHEALTHY)

# 恢复正常
app.force_ping_status(None)
```

强制状态设置后优先于自定义 `@app.ping` 处理函数生效；传入 `None` 清除强制状态，
恢复正常的健康检查逻辑。

### @app.websocket

注册 WebSocket 处理函数，处理 `/ws` 端点的连接。

```python
from starlette.websockets import WebSocket


@app.websocket
async def ws_handler(websocket: WebSocket, context: RequestContext = None):
    """WebSocket 处理函数"""
    await websocket.accept()
    
    try:
        while True:
            data = await websocket.receive_json()
            response = await process_message(data)
            await websocket.send_json(response)
    except WebSocketDisconnect:
        print("Client disconnected")
```

#### WebSocket 示例：聊天应用

```python
@app.websocket
async def chat_handler(websocket: WebSocket, context: RequestContext = None):
    await websocket.accept()
    session_id = context.session_id if context else "default"
    
    try:
        while True:
            message = await websocket.receive_text()
            response = await agent.chat(session_id, message)
            await websocket.send_text(response)
    except WebSocketDisconnect:
        await agent.end_session(session_id)
```

### @app.async_task

注册异步后台任务，任务执行状态会被自动追踪。

```python
@app.async_task
async def background_job(payload: dict):
    """后台异步任务"""
    await asyncio.sleep(10)
    result = await process_data(payload)
    return result


@app.entrypoint
async def handler(payload: dict, context: RequestContext = None):
    # 启动后台任务
    asyncio.create_task(background_job(payload))
    
    # 检查是否有运行中的任务
    if app.has_running_tasks():
        print("有后台任务正在执行")
    
    return {"status": "accepted"}
```

## RequestContext

`RequestContext` 是请求数据的不可变快照，包含请求的元信息。

### 属性

| 属性 | 类型 | 说明 |
|------|------|------|
| `request_id` | `Optional[str]` | 请求唯一标识符 |
| `session_id` | `Optional[str]` | 会话标识符 |
| `request` | `Optional[Any]` | 原始请求对象 |

### 使用示例

```python
@app.entrypoint
async def handler(payload: dict, context: RequestContext = None):
    if context:
        print(f"Request ID: {context.request_id}")
        print(f"Session ID: {context.session_id}")
        
        # 访问原始请求对象
        if context.request:
            headers = context.request.headers
            client_host = context.request.client.host
    
    return {"status": "ok"}
```

## AgentArtsRuntimeContext

`AgentArtsRuntimeContext` 是全局上下文管理器，基于 Python 的 `contextvars` 实现，支持异步安全的上下文访问。

### 核心特性

- **协程安全**: 每个异步任务都有独立的上下文视图
- **全局访问**: 在调用栈的任何位置都可以访问上下文数据
- **无需实例化**: 直接使用类方法访问

### 可用方法

| 方法 | 说明 |
|------|------|
| `get_session_id()` | 获取会话 ID |
| `set_session_id(value)` | 设置会话 ID |
| `get_request_id()` | 获取请求 ID |
| `set_request_id(value)` | 设置请求 ID |
| `get_user_id()` | 获取用户 ID |
| `set_user_id(value)` | 设置用户 ID |
| `get_workload_access_token()` | 获取工作负载访问令牌 |
| `set_workload_access_token(value)` | 设置工作负载访问令牌 |
| `get_user_token()` | 获取用户令牌 |
| `set_user_token(value)` | 设置用户令牌 |
| `get_oauth2_callback_url()` | 获取 OAuth2 回调 URL |
| `set_oauth2_callback_url(value)` | 设置 OAuth2 回调 URL |
| `clear()` | 清除所有上下文变量 |

### 使用示例

```python
from agentarts.sdk.runtime.context import AgentArtsRuntimeContext


@app.entrypoint
async def handler(payload: dict, context: RequestContext = None):
    # 方式一：通过 context 参数获取
    session_id = context.session_id if context else None
    
    # 方式二：通过全局上下文获取
    session_id = AgentArtsRuntimeContext.get_session_id()
    request_id = AgentArtsRuntimeContext.get_request_id()
    user_id = AgentArtsRuntimeContext.get_user_id()
    
    # 在深层调用中使用
    result = await process_with_context()
    
    return {"session_id": session_id}


async def process_with_context():
    """在任意函数中访问上下文"""
    session_id = AgentArtsRuntimeContext.get_session_id()
    # 使用 session_id 进行业务处理
    return {"processed": True, "session": session_id}
```

### OAuth2 集成示例

```python
@app.entrypoint
async def oauth_handler(payload: dict, context: RequestContext = None):
    # 获取用户令牌
    user_token = AgentArtsRuntimeContext.get_user_token()
    
    if not user_token:
        # 设置 OAuth2 回调 URL
        AgentArtsRuntimeContext.set_oauth2_callback_url("https://my-app/callback")
        return {"status": "authorization_required"}
    
    # 使用用户令牌调用 API
    result = await call_api_with_token(user_token)
    return result
```

## 完整示例

### LangGraph Agent

```python
import os
import asyncio
from typing import Dict, Any, TypedDict, Annotated
from operator import add

from agentarts.sdk import AgentArtsRuntimeApp, RequestContext
from agentarts.sdk.runtime.context import AgentArtsRuntimeContext

app = AgentArtsRuntimeApp()


class State(TypedDict):
    messages: Annotated[list, add]
    query: str
    response: str


class LangGraphAgent:
    def __init__(self):
        self.model_name = os.environ.get("OPENAI_MODEL_NAME", "gpt-4o-mini")
        self._graph = None

    def _build_graph(self):
        from langgraph.graph import StateGraph, END
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, AIMessage

        llm = ChatOpenAI(
            model=self.model_name,
            api_key=os.environ.get("OPENAI_API_KEY"),
            base_url=os.environ.get("OPENAI_BASE_URL"),
        )

        async def process_node(state: State) -> Dict[str, Any]:
            query = state.get("query", "")
            messages = state.get("messages", []) or [HumanMessage(content=query)]
            response = await llm.ainvoke(messages)
            return {
                "messages": [AIMessage(content=response.content)],
                "response": response.content,
            }

        workflow = StateGraph(State)
        workflow.add_node("process", process_node)
        workflow.set_entry_point("process")
        workflow.add_edge("process", END)
        return workflow.compile()

    async def run(self, query: str, session_id: str = None) -> Dict[str, Any]:
        graph = self._graph or self._build_graph()
        self._graph = graph
        result = await graph.ainvoke({
            "messages": [],
            "query": query,
            "response": ""
        })
        return {"response": result.get("response", "")}


_agent = LangGraphAgent()


@app.entrypoint
async def handler(payload: Dict[str, Any], context: RequestContext = None) -> Dict[str, Any]:
    query = payload.get("message", "")
    session_id = AgentArtsRuntimeContext.get_session_id()
    return await _agent.run(query, session_id)


@app.ping
def health_check():
    from agentarts.sdk.runtime.model import PingStatus
    return PingStatus.HEALTHY


if __name__ == "__main__":
    app.run()
```

### 流式输出 Agent

```python
import asyncio
from typing import AsyncGenerator
from agentarts.sdk import AgentArtsRuntimeApp, RequestContext

app = AgentArtsRuntimeApp()


@app.entrypoint
async def streaming_handler(payload: dict, context: RequestContext = None) -> AsyncGenerator:
    """流式输出示例"""
    message = payload.get("message", "")
    words = message.split()
    
    for i, word in enumerate(words):
        await asyncio.sleep(0.1)
        yield {
            "chunk": word,
            "index": i,
            "total": len(words),
        }
```

### WebSocket Agent

```python
from starlette.websockets import WebSocket
from agentarts.sdk import AgentArtsRuntimeApp, RequestContext
from agentarts.sdk.runtime.context import AgentArtsRuntimeContext

app = AgentArtsRuntimeApp()
sessions = {}


@app.websocket
async def ws_handler(websocket: WebSocket, context: RequestContext = None):
    await websocket.accept()
    session_id = context.session_id if context else "default"
    
    try:
        while True:
            data = await websocket.receive_json()
            message = data.get("message", "")
            
            # 处理消息
            response = await process_message(session_id, message)
            
            await websocket.send_json({
                "response": response,
                "session_id": session_id,
            })
    except Exception as e:
        print(f"WebSocket error: {e}")
    finally:
        if session_id in sessions:
            del sessions[session_id]


async def process_message(session_id: str, message: str) -> str:
    return f"Echo: {message}"
```

## 注意事项

1. **并发限制**: 默认最大并发请求数为 15，可通过 `max_concurrency` 参数配置，超出返回 503 错误
2. **上下文隔离**: 每个请求的上下文相互隔离，不会互相干扰
3. **流式响应**: 流式输出使用 SSE (Server-Sent Events) 格式
4. **健康检查**: 建议实现自定义健康检查逻辑，特别是有状态 Agent
5. **WebSocket 生命周期**: 需要自行处理连接的 accept、receive、send、close

## Managed Agent 自定义镜像接入

每个镜像用一个应用承载一个 Managed Agent。开发者编写适配器，把 pi、dsh 等 Harness 的事件转换为下表的响应。SDK 处理请求校验、SSE 编码、AG-UI 续传、停止和连接清理。模型选择、工具执行、业务历史、任务控制及真实用量由 Harness 提供。

网关地址前缀为 `/agents/{agent_name}/invocations`。镜像内注册以下相对路径，本地验证用 Starlette Mount 模拟网关移除前缀。专用客户端方法的首个参数为 `agent_name`，原来使用 `runtime_name=` 的调用需要更新。通用 `RuntimeClient.invoke_agent` 的运行时路径保持不变。

| 镜像接口 | RuntimeClient 方法 | 适配器回调与结果 |
|---|---|---|
| POST `/v1/chat/completions` | `invoke_chat` | `start_chat` 或 `answer_question` 返回事件异步迭代器 |
| POST `/v1/chat/playground` | `invoke_chat_playground` | `start_playground` 接收本轮临时配置，返回事件异步迭代器 |
| POST `/v1/chat/interrupt` | `invoke_chat_interrupt` | `interrupt` 返回带 `request_id`、`ok` 的回执字典 |
| GET `/v1/chat/history` | `show_chat_history` | `read_history` 返回 `messages` 和 `total_pages`，SDK 补发 `history.message` 结束帧 |
| POST `/openai/v1/chat/completions` | `invoke_openai_chat` | `openai_chat` 返回完整响应字典或异步 chunk 迭代器 |
| POST `/ag-ui/agent` | `invoke_agui` | `run_agui` 通过 `ctx.emit_text` 或 `ctx.emit` 发送事件 |
| POST `/ag-ui/agent/stop` | `stop_agui` | SDK 设置 `ctx.cancelled`，成功返回空的 HTTP 204 |

### 注册适配器

接口类型见 `agentarts.sdk.runtime.ManagedAgentHarness`，无需继承。可以直接参考 [EchoHarness](../../../examples/managed_agent/echo.py)，按实际 Harness 替换回调和认证逻辑。

```python
from agentarts.sdk.runtime import AgentArtsRuntimeApp, mount_managed_agent

app = AgentArtsRuntimeApp()
registration = mount_managed_agent(
    app, harness, authenticate=authenticate,
    bound_model="configured-model", reasoning_efforts=("low", "high"),
)
```

- 所有接口都要求 `X-Hw-Agentarts-Session-Id`，长度 1 到 64，仅字母、数字、下划线和连字符。可选的 `X-Hw-Agentgateway-User-Id` 是调用方提供的用户标识。存取会话状态时使用认证主体和会话 ID 隔离数据。
- `authenticate(request)` 校验真实凭据并返回 `(租户标识, 主体标识)`，失败返回 `None`。默认要求 Authorization。仅当可信网关已验证并消费认证头时使用 `trusted_gateway=True`，此时仍需回调验证转发身份。不要记录请求头、签名链接和模型密钥。
- 支持单独调用 `mount_managed_chat_http`、`mount_openai_chat_http`、`mount_agui_agent`。独立挂载 OpenAI 时回调名仍为 `start_chat`。同一路径只挂载一次。需要主动卸载全部协议时调用 `await registration.dispose()`。
- 建议用异步回调，阻塞型 Harness 应在工作线程或子进程运行。收到取消信号时清理任务和资源。SDK 不能替 Harness 终止外部进程。

### Managed Chat

- 新对话传 `query`，调试配置与 `query` 同级，`tools.mcp_config` 最多 10 项。回调每次产出 `{"event":"chat.delta","data":{"content":"你好"}}` 这样的字典，最后发送 `chat.final` 或 `chat.error`。SDK 补齐关联信息，等待下一帧时默认每 10 秒发送 keepalive。
- 提问用 `chat.ask_user_question` 并携带 `request_id`、`source`、`questions`。当前流结束。原会话用相同问题 ID 和来源发送 `status=answered` 及 `answers`，或发送 `status=skipped`。答案中的 `selected_options` 按题目顺序填写选项标签。成功消费后禁止重放。
- 中断意图包括 `cancel`（默认）、`supplement`、`pause`、`resume`。适配器在会话中定位进行中的任务，控制执行并返回回执。暂停和恢复应保持原流，成功取消或补充时原流发送 `chat.interrupt_result` 收尾。
- 历史页号 `page_idx` 从 1 开始，最多 10000，每页最多 50 条。工具事件名称按设计枚举为 `read_file`、`write_file`、`edit_file`、`bash`、`list_files`、`glob`、`grep`，适配器应在转换事件时检查名称。

### OpenAI Chat Completions

- 官方客户端使用 `https://<gateway>/agents/<agent_name>/invocations/openai/v1`，通过 `default_headers` 或 `extra_headers` 传会话头。HTTP 请求允许省略 `model`，官方客户端可以填写 `agentarts`。指定具体名称必须与 `bound_model` 一致。每次返回一个候选。
- `messages` 只接受按顺序排列的 user 消息，支持文本、图片、音频和文件。适配器接收原始参数，无需 SDK 代填模型或推理档位。`reasoning_efforts=()` 表示不支持指定档位，省略该配置时由适配器判断。对无法支持的参数应主动抛出 `OpenAIChatError(400, "unsupported_parameter", param="字段路径")`。
- 非流式返回 `chat.completion`。流式返回 `chat.completion.chunk`，首帧带 `delta.role=assistant`，全程保持相同的 id、created、model。结束原因为 `stop` 或 `tool_calls`。当前输入只支持 user，未定义客户端用 tool 角色回传结果的闭环。
- 按 [OpenAI 流式用量规则](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) 处理 `stream_options.include_usage`。启用后普通帧的 usage 为 null，适配器在结束帧后提供 `choices=[]` 和真实用量。无法提供时应在首帧前拒绝该选项。SDK 负责写入 `[DONE]`。建流后失败发送 error 帧并关闭，省略正常结束标记。

### AG-UI

- 执行请求必须带 `threadId`、`runId`、`messages`、`state`、`tools`、`context`、`forwardedProps`。普通执行使用新 runId 和 user 消息。无额外配置时使用空对象或空数组。`X-Channel-Id` 通过 `ctx.channel_id` 传入，默认 web。
- 执行、续传和停止均要求会话头与 threadId 一致。首帧为 `id: 0` 的 RUN_STARTED。续传沿用两个 ID，清空 messages，在 `forwardedProps.agentarts.attach.afterSequence` 填最后完整收到的序号。仅原实例仍在执行且缓存可用时补发更大的序号，每次执行仅允许一个接收连接。
- 停止只需两个 ID。活动流收到 `RUN_ERROR` 和 `RUN_CANCELLED`。已结束且记录仍在时重复停止返回 204，未知记录返回 404。用量放在终态事件的 usage 数组。原有人工续答扩展 `resume` 仅用于已发出中断的执行，与断线续传不同。

### 本地验证

在 Python 仓库根目录执行。示例仅监听回环地址，使用临时凭据和内存 EchoHarness。默认无需模型和云端账号。`--spec` 比对实际 HTTP 方法和路径，再用 SDK 校验文档里的请求和响应示例。安装 OpenAI Python 包后可以追加 `--openai` 检查官方客户端。

```bash
python examples/managed_agent/verify.py --spec ../api.yaml
python examples/managed_agent/verify.py --spec ../api.yaml --openai
python -m pytest -o addopts= -q tests/unit/sdk/runtime tests/unit/sdk/service tests/unit/sdk/utils/test_agui_wire.py
```

当前暂定版 YAML 的示例校验结果为 9 个请求、5 个响应。脚本检查的是示例与 SDK 的兼容性，不覆盖 OpenAPI 全部约束。预期输出包含 7 条 PASS 路径和 `PASS non-deprecated methods and paths 7`。回环测试覆盖对话、提问续答、临时配置、空闲中断回执、历史、OpenAI 和 AG-UI 执行与重复停止。运行中断、断线续传、认证失败、无效参数及跨会话隔离由单元测试覆盖。Echo 的用量按本地空白分词计算，不能用于推断实际模型消耗。
