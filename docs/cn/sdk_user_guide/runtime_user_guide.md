# Runtime SDK 用户指南

## 概述

AgentArts Runtime SDK 提供了将 Agent 封装为 HTTP/WebSocket 服务的能力。通过 `AgentArtsRuntimeApp` 类，您可以快速构建一个符合华为云 AgentArts 控制面标准的 Agent 服务。

本文同时介绍 Runtime 管理面方法（Agent 运行时及其访问方式、版本、规格、标签等云上资源的管理）的调用方式，请参见[管理面方法调用](#管理面方法调用)。

### 核心组件

| 组件 | 说明 |
|------|------|
| `AgentArtsRuntimeApp` | ASGI 应用程序，提供 HTTP/WebSocket 服务端点 |
| `RequestContext` | 请求上下文数据模型，包含 session_id、request_id 等信息 |
| `AgentArtsRuntimeContext` | 全局上下文管理器，基于 contextvars 实现，支持异步安全访问 |
| `ControlPlaneClient` | 管理面客户端，使用华为云SDK请求类管理 Agent 运行时等云上资源 |
| `RuntimeClient` | **数据面客户端**，提供 Agent 调用、文件上传下载、会话等数据面方法；管理面（Runtime/Endpoint 等）统一使用 `ControlPlaneClient` |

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

> **Note:** 更多环境变量配置请参考 环境变量配置指南。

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

## 管理面方法调用

> **须知**
>
> 为与华为云SDK保持同步更新，管理面方法的调用方式发生变更，需使用请求类构造参数，调用后返回对应的响应类。原有调用方式暂时保留，后续不再更新，计划下线，建议您尽快完成切换。

Runtime 管理面方法用于管理 Agent 运行时（Runtime）、访问方式（Endpoint）、版本、规格与标签等云上资源。新的调用方式通过 `ControlPlaneClient` 发起：

```python
from agentarts.sdk.service import ControlPlaneClient

cp = ControlPlaneClient("cn-southwest-2")
```

异步调用使用 `cp.async_client`，方法名以 `_async` 结尾。客户端的区域、服务端地址、SSL 校验、超时、重试等配置说明，请参见[管理面API调用方式变更说明](management_plane_migration.md)。

**表1** 存量管理面方法对照

`RuntimeClient` 类（`from agentarts.sdk.service import RuntimeClient`）提供的以下存量管理面方法暂时保留：

| 存量管理面方法（暂时保留） | 新方法 | 说明 |
| --- | --- | --- |
| create_agent | **create_core_runtime** | 创建 Agent 运行时。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| update_agent | **update_core_runtime** | 更新 Agent 运行时。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| get_agents | **list_core_runtimes** | 查询 Agent 运行时列表。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| find_agent_by_name | **list_core_runtimes** | 按名称精确查询，使用 `name` 与 `match_type="EXACT"` 参数。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| find_agent_by_id | **show_core_runtime** | 获取 Agent 运行时详情。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| delete_agent_by_name | **list_core_runtimes** + **delete_core_runtime** | 先按名称精确查询，再按 ID 删除。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| create_or_update_agent | **list_core_runtimes** + **create_core_runtime** / **update_core_runtime** | 先按名称查询，存在则更新，不存在则创建。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| create_agent_endpoint | **create_core_runtime_endpoint** | 创建访问方式。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| update_agent_endpoint | **update_core_runtime_endpoint** | 更新访问方式。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| delete_agent_endpoint | **delete_core_runtime_endpoint** | 删除访问方式。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| find_agent_endpoint | **show_core_runtime_endpoint** | 获取访问方式详情。存量方法，后续不再更新，计划下线。建议改用新方法。 |

访问方式的存量方法按名称（`endpoint_name`）定位资源，新方法使用访问方式 ID（`endpoint_id`），可通过 `list_core_runtime_endpoints` 返回的 `items` 中的 `id` 字段获取。

> **已知限制**：存量访问方式方法（`create_agent_endpoint`、`update_agent_endpoint`、`find_agent_endpoint`、`delete_agent_endpoint`）构造的请求与服务端当前契约不一致（创建缺少 `name` 字段，查询/更新/删除把名称当 `endpoint_id` 发送），调用会返回 400。请改用新的访问方式方法（`create_core_runtime_endpoint` 等），待存量方法修复前不要使用。

**存量方法调用示例**

```python
from agentarts.sdk.service import RuntimeClient

runtime_client = RuntimeClient(region_id="cn-southwest-2")

# 创建 Agent：artifact_source_config 与 identity_config 为必填；
# 只传 name/description 会返回 400：Artifact source cannot be null
# 镜像地址必须是有效 URL 格式（形如 swr.<region>.myhuaweicloud.com/<org>/<repo>:<tag>），
# 含尖括号的占位符会被服务端拒绝：Image URL must be a valid URL format
image_url = "swr.cn-southwest-2.myhuaweicloud.com/my-org/my-repo:latest"   # 替换为你的镜像地址
agent = runtime_client.create_agent(
    name="my-agent",
    description="my agent description",
    artifact_source_config={"url": image_url},
    identity_config={"authorizer_type": "IAM"},
)
agent_id = agent["id"]

# 更新（只传需要修改的字段）
runtime_client.update_agent(agent_id, description="updated description")

# 列表（limit 不得小于 10，返回运行时列表）、按名称查找、按 ID 查找
agents = runtime_client.get_agents(limit=10)
found = runtime_client.find_agent_by_name("my-agent")
detail = runtime_client.find_agent_by_id(agent_id)

# 删除（内部先按名称查 ID，再删除）
runtime_client.delete_agent_by_name("my-agent")
```

访问方式列表查询（`list_core_runtime_endpoints`）、版本列表查询（`list_core_runtime_versions`）、规格查询（`list_core_runtime_specs`）以及运行时与访问方式的标签管理方法为本次新增开放的管理面方法，没有对应的存量方法，直接使用新的调用方式即可，方法清单见表2。

**表2** 管理面方法请求与响应类

| 分类 | 新方法 | 请求类 | 响应类 |
| --- | --- | --- | --- |
| Agent 运行时管理 | create_core_runtime | CreateCoreRuntimeRequest | CreateCoreRuntimeResponse |
| Agent 运行时管理 | show_core_runtime | ShowCoreRuntimeRequest | ShowCoreRuntimeResponse |
| Agent 运行时管理 | list_core_runtimes | ListCoreRuntimesRequest | ListCoreRuntimesResponse |
| Agent 运行时管理 | update_core_runtime | UpdateCoreRuntimeRequest | UpdateCoreRuntimeResponse |
| Agent 运行时管理 | delete_core_runtime | DeleteCoreRuntimeRequest | DeleteCoreRuntimeResponse |
| 访问方式管理 | create_core_runtime_endpoint | CreateCoreRuntimeEndpointRequest | CreateCoreRuntimeEndpointResponse |
| 访问方式管理 | show_core_runtime_endpoint | ShowCoreRuntimeEndpointRequest | ShowCoreRuntimeEndpointResponse |
| 访问方式管理 | list_core_runtime_endpoints | ListCoreRuntimeEndpointsRequest | ListCoreRuntimeEndpointsResponse |
| 访问方式管理 | update_core_runtime_endpoint | UpdateCoreRuntimeEndpointRequest | UpdateCoreRuntimeEndpointResponse |
| 访问方式管理 | delete_core_runtime_endpoint | DeleteCoreRuntimeEndpointRequest | DeleteCoreRuntimeEndpointResponse |
| 版本与规格 | list_core_runtime_versions | ListCoreRuntimeVersionsRequest | ListCoreRuntimeVersionsResponse |
| 版本与规格 | list_core_runtime_specs | ListCoreRuntimeSpecsRequest | ListCoreRuntimeSpecsResponse |
| 运行时标签 | batch_create_core_runtime_tags | BatchCreateCoreRuntimeTagsRequest | BatchCreateCoreRuntimeTagsResponse |
| 运行时标签 | batch_delete_core_runtime_tags | BatchDeleteCoreRuntimeTagsRequest | BatchDeleteCoreRuntimeTagsResponse |
| 运行时标签 | list_core_runtime_tags | ListCoreRuntimeTagsRequest | ListCoreRuntimeTagsResponse |
| 运行时标签 | list_all_core_runtime_tags | ListAllCoreRuntimeTagsRequest | ListAllCoreRuntimeTagsResponse |
| 运行时标签 | list_core_runtime_by_tags | ListCoreRuntimeByTagsRequest | ListCoreRuntimeByTagsResponse |
| 运行时标签 | show_core_runtime_nums_by_tags | ShowCoreRuntimeNumsByTagsRequest | ShowCoreRuntimeNumsByTagsResponse |
| 访问方式标签 | batch_create_core_runtime_endpoint_tags | BatchCreateCoreRuntimeEndpointTagsRequest | BatchCreateCoreRuntimeEndpointTagsResponse |
| 访问方式标签 | batch_delete_core_runtime_endpoint_tags | BatchDeleteCoreRuntimeEndpointTagsRequest | BatchDeleteCoreRuntimeEndpointTagsResponse |
| 访问方式标签 | list_core_runtime_endpoint_tags | ListCoreRuntimeEndpointTagsRequest | ListCoreRuntimeEndpointTagsResponse |
| 访问方式标签 | list_all_core_runtime_endpoint_tags | ListAllCoreRuntimeEndpointTagsRequest | ListAllCoreRuntimeEndpointTagsResponse |
| 访问方式标签 | list_core_runtime_endpoint_by_tags | ListCoreRuntimeEndpointByTagsRequest | ListCoreRuntimeEndpointByTagsResponse |
| 访问方式标签 | show_core_runtime_endpoint_nums_by_tags | ShowCoreRuntimeEndpointNumsByTagsRequest | ShowCoreRuntimeEndpointNumsByTagsResponse |

字段说明、是否必选、取值范围请参见[API参考](https://support.huaweicloud.com/api-agentarts/agentarts_07_0001.html)中对应接口页。

**创建 Agent 运行时**

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    CreateCoreRuntimeRequest,
    CreateCoreRuntimeRequestBody,
)

cp = ControlPlaneClient("cn-southwest-2")
resp = cp.sync_client.create_core_runtime(
    CreateCoreRuntimeRequest(
        body=CreateCoreRuntimeRequestBody(name="your_agent_name")
    )
)
print(resp.id)
```

`name` 在账号下唯一，以小写字母开头、小写字母或数字结尾，可包含小写字母、数字和中划线，长度 2-48 个字符。制品来源（`artifact_source`）、环境变量（`environment_variables`）、网络配置（`network_config`）等其他字段使用对应的模型类构造，请参见API参考。

**查询 Agent 运行时列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreRuntimesRequest

resp = cp.sync_client.list_core_runtimes(
    ListCoreRuntimesRequest(offset=1, limit=10)  # 存量 get_agents 默认 offset=1、limit=10
)
print(resp.total)
for item in resp.items or []:
    print(item.id, item.name, item.status)
```

响应字段为 `total`（总数）与 `items`（运行时列表），列表项包含 `id`、`name`、`status`、`description`、`arch`、`created_at`、`updated_at`、`latest_version`、`agent_gateway_id`、`tags` 等字段。

**按名称精确查询并删除**

```python
from huaweicloudsdkagentarts.v1 import DeleteCoreRuntimeRequest, ListCoreRuntimesRequest

resp = cp.sync_client.list_core_runtimes(
    ListCoreRuntimesRequest(name="your_agent_name", match_type="EXACT")
)
target = next(
    (item for item in (resp.items or []) if item.name == "your_agent_name"),
    None,
)
if target is not None:
    cp.sync_client.delete_core_runtime(
        DeleteCoreRuntimeRequest(runtime_id=target.id)
    )
```

`match_type` 取值为 `EXACT`（精确匹配）或 `FUZZY`（模糊匹配），默认 `FUZZY`，与 `name` 参数配合使用。

**获取 Agent 运行时详情**

```python
from huaweicloudsdkagentarts.v1 import ShowCoreRuntimeRequest

resp = cp.sync_client.show_core_runtime(
    ShowCoreRuntimeRequest(runtime_id="your_runtime_id")
)
print(resp.name, resp.status, resp.latest_version)
```

可选参数 `version` 用于查询指定版本的详情，不指定时返回最新版本。

**更新 Agent 运行时**

```python
from huaweicloudsdkagentarts.v1 import (
    UpdateCoreRuntimeRequest,
    UpdateCoreRuntimeRequestBody,
)

resp = cp.sync_client.update_core_runtime(
    UpdateCoreRuntimeRequest(
        runtime_id="your_runtime_id",
        body=UpdateCoreRuntimeRequestBody(description="新的描述"),
    )
)
print(resp.latest_version)
```

> **与存量 update_agent 的差异**：存量在未传 `description` 时仍会发送空串（即清空描述），并支持透传 `network_config`/`agent_gateway_id`；新接口只发送显式字段，且 `network_config`/`agent_gateway_id`/`arch` 为创建时字段，`update_core_runtime` 不接受。若要复刻存量“未传描述即清空”的效果，显式传 `description=""`；这两个创建时字段无法通过新 update 修改。

**创建访问方式**

```python
from huaweicloudsdkagentarts.v1 import (
    CreateCoreRuntimeEndpointRequest,
    CreateCoreRuntimeEndpointRequestBody,
)

resp = cp.sync_client.create_core_runtime_endpoint(
    CreateCoreRuntimeEndpointRequest(
        runtime_id="your_runtime_id",
        body=CreateCoreRuntimeEndpointRequestBody(name="default"),
    )
)
print(resp.id)
```

可通过 `target_version_name` 指定目标版本，通过 `routing_config` 配置版本流量权重，请参见API参考。

**查询访问方式列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreRuntimeEndpointsRequest

resp = cp.sync_client.list_core_runtime_endpoints(
    ListCoreRuntimeEndpointsRequest(runtime_id="your_runtime_id", limit=10)
)
print(resp.total)
for item in resp.items or []:
    print(item.id, item.name, item.target_version_name)
```

**删除访问方式**

```python
from huaweicloudsdkagentarts.v1 import DeleteCoreRuntimeEndpointRequest

cp.sync_client.delete_core_runtime_endpoint(
    DeleteCoreRuntimeEndpointRequest(
        runtime_id="your_runtime_id",
        endpoint_id="your_endpoint_id",
    )
)
```

**获取访问方式详情并更新**

```python
from huaweicloudsdkagentarts.v1 import (
    ShowCoreRuntimeEndpointRequest,
    UpdateCoreRuntimeEndpointRequest,
    UpdateCoreRuntimeEndpointRequestBody,
)

detail = cp.sync_client.show_core_runtime_endpoint(
    ShowCoreRuntimeEndpointRequest(
        runtime_id="your_runtime_id",
        endpoint_id="your_endpoint_id",
    )
)
print(detail.id, detail.name, detail.target_version_name)

cp.sync_client.update_core_runtime_endpoint(
    UpdateCoreRuntimeEndpointRequest(
        runtime_id="your_runtime_id",
        endpoint_id="your_endpoint_id",
        body=UpdateCoreRuntimeEndpointRequestBody(
            description="新的描述",
            target_version_name="v2",
        ),
    )
)
```

**按名称定位访问方式（等价存量按 endpoint_name 操作）**

存量的`update_agent_endpoint`/`delete_agent_endpoint`/`find_agent_endpoint`按名称定位，新接口使用`endpoint_id`。等价写法为先查列表取 ID：

```python
from huaweicloudsdkagentarts.v1 import (
    DeleteCoreRuntimeEndpointRequest,
    ListCoreRuntimeEndpointsRequest,
)

endpoints = cp.sync_client.list_core_runtime_endpoints(
    ListCoreRuntimeEndpointsRequest(runtime_id="your_runtime_id", limit=100)
)
endpoint = next(
    (item for item in (endpoints.items or []) if item.name == "your_endpoint_name"),
    None,
)
if endpoint is not None:
    cp.sync_client.delete_core_runtime_endpoint(
        DeleteCoreRuntimeEndpointRequest(
            runtime_id="your_runtime_id",
            endpoint_id=endpoint.id,
        )
    )
```

**查询版本列表与运行时规格**

```python
from huaweicloudsdkagentarts.v1 import (
    ListCoreRuntimeVersionsRequest,
    ListCoreRuntimeSpecsRequest,
)

resp = cp.sync_client.list_core_runtime_versions(
    ListCoreRuntimeVersionsRequest(runtime_id="your_runtime_id", limit=10)
)
print(resp.total)
for item in resp.items or []:
    print(item.version)

specs_resp = cp.sync_client.list_core_runtime_specs(ListCoreRuntimeSpecsRequest())
for spec in specs_resp.specs or []:
    print(spec.cpu_milli_cores, spec.memory_size)
```

**为 Agent 运行时添加标签**

```python
from huaweicloudsdkagentarts.v1 import (
    BatchCreateCoreRuntimeTagsRequest,
    BatchCreateCoreRuntimeTagsRequestBody,
    CoreRunTagForPostTMS,
)

cp.sync_client.batch_create_core_runtime_tags(
    BatchCreateCoreRuntimeTagsRequest(
        runtime_id="your_runtime_id",
        body=BatchCreateCoreRuntimeTagsRequestBody(
            tags=[CoreRunTagForPostTMS(key="env", value="prod")]
        ),
    )
)
```

**查询与删除运行时标签**

```python
from huaweicloudsdkagentarts.v1 import (
    BatchDeleteCoreRuntimeTagsRequest,
    BatchDeleteRuntimeTagsRequestBody,
    CoreRunTagForPostTMS,
    ListCoreRuntimeTagsRequest,
)

tags_resp = cp.sync_client.list_core_runtime_tags(
    ListCoreRuntimeTagsRequest(runtime_id="your_runtime_id")
)
for tag in tags_resp.tags or []:
    print(tag.key, tag.value)

cp.sync_client.batch_delete_core_runtime_tags(
    BatchDeleteCoreRuntimeTagsRequest(
        runtime_id="your_runtime_id",
        body=BatchDeleteRuntimeTagsRequestBody(
            tags=[CoreRunTagForPostTMS(key="env", value="prod")]
        ),
    )
)
```

查询账号下所有运行时标签使用 `list_all_core_runtime_tags`；按标签过滤运行时使用 `list_core_runtime_by_tags`；按标签统计运行时数量使用 `show_core_runtime_nums_by_tags`。访问方式标签方法与运行时标签方法一一对应，资源 ID 参数为 `endpoint_id`，方法清单见表2。

Agent 调用（`invoke_agent`）、命令执行（`exec_command`）、文件上传下载（`upload_files`/`download_files`）、会话管理（`start_session`/`stop_session`）等数据面方法，以及本文介绍的 `AgentArtsRuntimeApp` 服务端能力的调用方式不变，无需修改。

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
