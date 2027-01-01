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
- `messages` 只接受按顺序排列的 user 消息，支持文本、图片、音频和文件。普通对话只传本轮输入，历史由 Harness 管理。客户端和服务端都将顶层 `reasoning_effort: null` 视为未传，不补默认档位，也不修改调用者的原始字典。字符串 `"none"` 是明确的档位，仍要校验模型能力。`reasoning_efforts=()` 表示不支持指定档位，省略该配置时由适配器判断。对无法支持的参数应主动抛出 `OpenAIChatError(400, "unsupported_parameter", param="字段路径")`。
- 图片片段中的 `image_url.url` 必须是至少包含一个非空白字符的字符串。SDK 原样透传，保留首尾空格，不校验 URI 格式或下载图片。Harness 决定是否支持完整 URL、Base64 Data URL 或自定义资源标识，并检查资源可用性。`detail` 仍按枚举校验。
- 文件内容片段要求 `type=file` 和 `file` 对象。`file_id`、`file_data`、`filename` 均为可选字符串。SDK 不读取本地文件，不检查字段组合。Harness 负责判断文件是否可用。对接 [OpenAI Chat Completions](https://developers.openai.com/api/docs/guides/file-inputs) 时请通过上传后的文件 ID 或 Base64 数据提供 PDF，仅传文件名无法提供文件内容。
- 除明确禁止的字段外，SDK 只校验 `model`、`messages`、`stream`、`stream_options` 和 `reasoning_effort` 及其已定义的子字段。`query` 和 `agent_config` 属于 Managed Chat，在此接口中禁用。
- `temperature`、`n`、`response_format`、`stream_options.include_obfuscation` 等未定义参数和自定义扩展均原样传给 Harness，由 Harness 决定如何校验和处理。响应仍只允许一个候选。不能满足多候选请求时，Harness 应返回参数错误。
- 非流式返回 `chat.completion`。Harness 未提供用量或返回 `usage=None` 时，服务端省略 `usage` 字段。已有的用量统计原样保留，包括值为 0 的计数。
- 流式返回 `chat.completion.chunk`，首帧带 `delta.role=assistant`，全程保持相同的 id、created、model。中间帧的 `finish_reason` 为 `null`，正常结束时仅允许 `stop`。
- Python 客户端 `RuntimeClient.invoke_openai_chat` 会校验完整响应和每个流式数据块。必填字段缺失、标识变化、候选数量或用量结构错误会抛出 `RuntimeProtocolError`。响应中允许扩展的对象保留额外字段，`message` 和 `delta` 仅允许 `role`、`content`。
- 使用 `with` 并读取流直到迭代结束。流内返回错误、收到 `[DONE]` 前缺少 `stop` 或连接在 `[DONE]` 前结束时会抛出 `RuntimeStreamError`。已收到的片段可能只是部分答复，提前退出迭代无法验证完整性。
- Harness 在内部完成工具调用，只输出最终答复或其文本片段。HTTP 请求包含 `tools`、`tool_choice`、`parallel_tool_calls`、`functions` 或 `function_call` 时返回 400 和对应的 `error.param`，Python 客户端会在发送前拒绝这些参数。适配器应先处理模型返回的工具请求，再向 SDK 提交文本答复。
- 设置 `stream_options.include_usage=true` 时，普通帧和 `stop` 帧的 `usage` 均为 `null`。Harness 有真实统计时，在 `stop` 帧之后追加一帧 `choices=[]` 和用量对象。没有统计时，Harness 在 `stop` 帧后正常结束迭代，SDK 直接写入 `[DONE]`。无需补零或发送空用量帧。未开启时不返回 `usage`。开启后，客户端也接受普通帧和结束帧省略 `usage` 的写法。缺少 `stop` 或用量帧格式错误仍按流异常处理。

### AG-UI

- 执行请求必须带 `threadId`、`runId`、`messages`、`state`、`context`、`forwardedProps`。普通执行使用新 runId 和 user 消息。无额外配置时使用空对象或空数组。`X-Channel-Id` 通过 `ctx.channel_id` 传入，默认 web。
- 执行、续传和停止均要求会话头与 threadId 一致。新执行通常从 `id: 0` 的 RUN_STARTED 开始。客户端也接受首帧 RUN_ERROR。续传沿用两个 ID，清空 messages，在 `forwardedProps.agentarts.attach.afterSequence` 填最后完整收到的序号。仅原实例仍在执行且缓存可用时补发更大的序号，每次执行仅允许一个接收连接。
- AgentArts 扩展接口 `POST /ag-ui/agent/stop` 的请求体只需 threadId 和 runId。204 表示已受理或执行已结束，未知记录返回 404。请读取原事件流的终态。正常取消或达到执行时限且能有序收尾时，收到 `RUN_FINISHED` 和 `outcome.type=cancelled`，可带 usage，不带 result 或待答中断。无法有序收尾时收到 `RUN_ERROR`。旧版客户端若只判断 `RUN_CANCELLED`，需补充对 cancelled 终态的判断。参见 [AG-UI 1.0 生命周期](https://docs.ag-ui.com/spec/1.0/events/lifecycle#cancelled-runs)。
- 按 [AG-UI 1.0 HTTP/SSE 规范](https://docs.ag-ui.com/spec/1.0/basic/transports/http-sse#errors)，建流前失败返回 HTTP 错误。建流后失败发送 `RUN_ERROR`，message 必填，code 可选。HTTP 200 仅表示已建流，未收到终态就断开应当视为流不完整。请将迭代器读到结束。若 RUN_FINISHED 后又收到 RUN_ERROR，以最后的错误为准。提前退出请使用 with 释放连接。
- 两个 POST 接口的 SDK 错误体均为 JSON，例如 `{"error":{"code":"ORIGIN_NOT_ALLOWED","message":"Origin not allowed"}}`。平台网关可能返回其他结构。公共状态包括 400 参数无效、401 鉴权失败、403 来源不允许、404 找不到执行、408 读取请求体超时或中断、413 内容超限、415 媒体类型不支持、500 内部错误、503 运行时正在关闭。执行接口还可能返回 409 执行冲突、429 容量不足。
- `threadId` 与会话头一致，长度为 1～64 个字符，仅允许英文字母、数字、下划线和连字符。`runId`、可选的 `parentRunId`、Harness 返回的中断 `id` 和人工续答的 `interruptId` 均为 1～128 个字符。`runId` 不允许 ASCII 控制字符。
- 标识符不会被截断。无效的执行、停止或续答请求返回 HTTP 400。Harness 返回无效的中断 ID 时，当前执行以 `RUN_ERROR` 结束，不发布该中断。

#### 请求扩展字段

将自定义参数放在 `forwardedProps` 中。SDK 保留自定义数据，`forwardedProps.agentarts` 供平台续传等功能使用。未约定的顶层字段不保证透传。

本期仅支持服务端工具。即使 Harness 提供了 `outcome.pendingToolCallIds`，SDK 也会在发送执行终态前移除此字段。不要让前端通过 `role: tool` 回传结果。

`tools` 是可选扩展。传入时，SDK 原样交给 Harness，不校验其内部结构，也不把它作为授权依据。省略时不补默认值。Harness 负责选择、授权和执行工具。`ctx.call_tool()` 只产生工具调用事件，与请求中的工具列表无关。

客户端传入 `protocolVersion` 时，Python SDK 原样转交给 Harness，省略时不填默认值。SDK 不进行版本协商，传入该字段不会切换协议。`RUN_STARTED.protocolVersion` 仍由事件生产者声明，SDK 不会自动回显请求值。

#### 文本和推理分片

Harness 决定每个 `delta` 的长度。SDK 不按字符数自动拆分。`TEXT_MESSAGE_CHUNK` 和 `REASONING_MESSAGE_CHUNK` 会展开成对应的开始、内容和结束事件，每个 `delta` 保留原有边界。

Python SDK 对每个输出事件的完整 JSON 按 UTF-8 编码计量，上限为 1 MiB（1,048,576 字节）。事件类型、消息 ID、元数据和 JSON 转义都占用空间。预计超限时，请在 Harness 中分片并复用同一 `messageId`。超限会导致当前执行返回 `RUN_ERROR`。

#### 工具的多模态结果

通过 `ctx.tool_result(call_id, content)` 或直接发送 `TOOL_CALL_RESULT` 返回工具结果。字符串保持原样。符合 `AguiContentPart` 的数组在事件流和 `ctx.messages` 中都保留数组结构、顺序和元数据。普通 JSON 对象和其他业务列表沿用 JSON 字符串格式。

```python
ctx.tool_result(call_id, [
    {"type": "text", "text": "生成的报表"},
    {"type": "image", "source": {"type": "url", "value": "https://example.com/report.png"}},
    {"type": "document", "source": {"type": "file", "value": "report-id"}},
])
```

数组允许 0 到 1000 项，支持 `text`、`image`、`audio`、`video` 和 `document`。媒体来源支持 `url`、`file` 和 `data`，使用 `data` 时必须包含 `mimeType`。单个事件编码后仍受 1 MiB 限制，大文件建议使用 URL 或文件引用。

#### 人工续答（Resume）

1. Harness 调用 `ctx.interrupt(questions, checkpoint)` 保存待答问题和恢复所需的状态。客户端收到 `RUN_FINISHED` 且 `outcome.type=interrupt` 后，读取 `outcome.interrupts`。原执行和 SSE 连接已结束。
2. 用相同身份、会话头和 `threadId` 再次请求 `POST /ag-ui/agent`，使用新的 `runId`。无新消息时传 `messages: []`，不要携带 `forwardedProps.agentarts.attach`。新执行从事件序号 0 开始。
3. 每个待处理中断对应一个 `resume` 条目。Harness 从 `ctx.resume` 读取答复，从 `ctx.checkpoint` 恢复业务状态，并按自己的 `responseSchema` 校验答案。

在本地 EchoHarness 中，发送用户消息 `/approve-demo` 触发一次模拟审批。假设返回的中断 ID 为 `approval-001`，会话头为 `sess-002`，可按下例续答。实际调用请替换为服务端返回的 ID。

```json
{
  "threadId": "sess-002",
  "runId": "run-003",
  "messages": [],
  "state": {},
  "context": [],
  "forwardedProps": {},
  "resume": [{"interruptId": "approval-001", "status": "resolved", "payload": true}]
}
```

本例用布尔值表示审批结果。`resolved` 配合 `true` 表示批准，配合 `false` 表示拒绝。放弃回答时使用 `cancelled` 并省略 `payload`。每种结果都需要重新触发一次审批。可选的 `metadata` 对象随答复传给 Harness。

漏答返回 `INCOMPLETE_RESUME`，中断 ID 重复、未知或已经消费返回 `INVALID_RESUME`，对过期中断提交 `resolved` 返回 `EXPIRED_INTERRUPT`。这些情况均返回 HTTP 400。复用已有的执行 ID 会返回 HTTP 409 和 `RUN_ALREADY_EXISTS`。

### 本地验证

在 Python 仓库根目录执行。示例仅监听回环地址，使用临时凭据和内存 EchoHarness。默认无需模型和云端账号。`--spec` 比对实际 HTTP 方法和路径，再用 SDK 校验文档里的请求和响应示例。安装 OpenAI Python 包后可以追加 `--openai` 检查官方客户端。

```bash
python examples/managed_agent/verify.py --spec ../api.yaml
python examples/managed_agent/verify.py --spec ../api.yaml --openai
python -m pytest -o addopts= -q tests/unit/sdk/runtime tests/unit/sdk/service tests/unit/sdk/utils/test_agui_wire.py
```

当前暂定版 YAML 的示例校验结果为 12 个请求、9 个响应。脚本检查的是示例与 SDK 的兼容性，不覆盖 OpenAPI 全部约束。预期输出包含 7 条 PASS 路径和 `PASS non-deprecated methods and paths 7`。回环测试覆盖对话、提问续答、临时配置、空闲中断回执、历史、OpenAI、AG-UI 执行与重复停止，以及人工审批的批准、拒绝和取消。运行中断、断线续传、认证失败、无效参数及跨会话隔离由单元测试覆盖。Echo 的用量按本地空白分词计算，不能用于推断实际模型消耗。
