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

## AG-UI 与 Managed Chat

在应用启动前挂载所需的协议。仅创建 `AgentArtsRuntimeApp` 时，原有 `/invocations`、`/ping` 和 `/ws` 保持原来的行为。部署到 AgentArts 时使用前缀匹配，客户端会自动在容器路径前加上 `/runtimes/{runtime_name}/invocations`。请将数据面地址配置为网关源地址。

| 容器路径 | 客户端方法 | 返回内容 |
|---|---|---|
| POST /ag-ui | `invoke_agui` | 按 type 区分的事件，RUN_FINISHED 或 RUN_ERROR 结束 |
| POST /v1/chat/completions | `invoke_chat` | 发起对话或提交续答，保留 SSE 的 event、id 和 data |
| POST /v1/chat/playground | `invoke_chat_playground` | 仅本轮生效的配置，需提供调试回调 |
| POST /v1/chat/interrupt | `invoke_chat_interrupt` | 单个 JSON 回执，省略请求体时默认为 cancel |
| GET /v1/chat/history | `show_chat_history` | 按页读取历史，空页仍有 status 为 done 的终帧 |

### 挂载服务端

```python
from agentarts.sdk.runtime import AgentArtsRuntimeApp, create_agui_agent, mount_managed_chat_http


def configure(app: AgentArtsRuntimeApp, authenticate, adapter):
    async def execute(body, run):
        run.emit_text("已收到请求")
        return {"result": {"ok": True}}

    store = create_agui_agent(
        app, authenticate=authenticate, execute=execute,
        resolve_session_scope=lambda request, principal: request.headers["x-hw-agentarts-session-id"],
    )
    mount_managed_chat_http(app, adapter, authenticate=authenticate)
    return store
```

`authenticate(request)` 应返回非空字符串组成的 `(tenant, subject)`。在应用关停时调用 `store.close()`。适配器实现 `start_chat`、`answer_question`、`read_history` 和 `interrupt`，按需实现 `start_playground`。流式回调可返回异步迭代器或 `ChatExecution`。后者可通过 `execution_done` 指明后台执行的实际完成时间。参考 [协议测试](../../../tests/unit/sdk/runtime/test_chat_protocols.py)。

### 调用客户端

```python
from agentarts.sdk.service import RuntimeClient


def chat(client: RuntimeClient, runtime: str, session: str):
    with client.invoke_chat(runtime, session, {"query": "查询订单"}) as stream:
        for frame in stream:
            if frame["event"] == "chat.ask_user_question":
                return frame["data"]
            if frame["event"] in {"chat.final", "chat.error"}:
                return frame
    return None
```

`with` 在提前退出时释放连接。调用 `invoke_agui` 时迭代得到的是 AG-UI 事件本身。收到 RUN_ERROR 时请按业务失败处理，缺少终态时会抛出 `RuntimeStreamError`。

### 接入约束

- 示例中的认证函数由应用提供，应验证调用凭据并返回稳定的租户和主体。认证失败时拒绝访问。会话 ID 和用户 ID 不能代替认证。使用 IAM V11 时不要再附带 Bearer 令牌。
- 新对话由服务端生成轮次 ID。收到 `chat.ask_user_question` 时，从 `data.request_id` 读取问题 ID，保留原 `source` 和会话。续答中的 `status` 取 `answered` 或 `skipped`。回答示例见下方。外层 SSE 的 id 可以仍是原轮次 ID。
- 业务适配器负责验证问题归属、原子消费答案、历史持久化和中断行为。只有实现 Playground 回调时才挂载调试路由并启用进程内问题跟踪。适配器在续答时可返回所属轮次 ID，已跟踪的问题会核对该 ID。
- 首帧或心跳前执行失败会返回 HTTP 500 和 JSON。流已开始时服务端通过 `chat.error` 结束。正常完成不会触发 Managed Chat 的取消信号，提前断开时适配器应尽快停止相关工作。
- AG-UI 的相同请求可重放已保留的消息和状态快照。相同 runId 携带不同输入会返回 409。恢复中断时保留 threadId，使用新的 runId，并在 resume 数组中逐项回答待处理的 interruptId。
- 默认存储在进程内。持久化存储使用应用独占的私有目录和独立密钥，不同进程不要共享同一文件。需要隔离会话时请明确设置会话范围解析函数。

```json
{
  "request_id": "question-1",
  "source": "permission_interrupt",
  "status": "answered",
  "answers": [{"selected_options": ["yes"]}]
}
```
