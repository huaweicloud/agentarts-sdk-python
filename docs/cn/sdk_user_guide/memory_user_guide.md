# Memory SDK 使用指南

## 概述

AgentArts Memory SDK 提供记忆管理功能，支持创建、存储和检索对话记忆。本文档介绍如何使用 Memory SDK 进行记忆空间的创建、会话管理和记忆操作。

## 环境要求

- Python 3.10+
- 已安装 AgentArts SDK：`pip install agentarts-sdk`

## 认证配置

### 华为云 AK/SK 认证

Memory SDK 使用华为云 AK/SK 进行身份认证。请通过以下方式配置：

**方式一：环境变量配置（推荐）**

```bash
# 设置华为云 AK/SK
export HUAWEICLOUD_SDK_AK="your-access-key"
export HUAWEICLOUD_SDK_SK="your-secret-key"
```

### 获取 AK/SK

1. 登录华为云控制台
2. 进入"我的凭证"页面
3. 在"访问密钥"标签页创建或查看 AK/SK

### 数据面端点配置

Memory 数据面端点可以通过以下方式配置（按优先级排序）：

1. **环境变量**（最高优先级）：
   ```bash
   export AGENTARTS_MEMORY_DATA_ENDPOINT="https://memory.cn-north-4.huaweicloud-agentarts.com"
   ```

2. **初始化参数**：
   ```python
   memoryClient = MemoryClient(
       region_name="cn-north-4",
       endpoint="https://your-custom-endpoint.com"
   )
   ```

3. **默认值**：SDK 内置默认端点 `https://memory.{region}.huaweicloud-agentarts.com`

> **Note:** 更多环境变量配置请参考 环境变量配置指南。

### API Key 配置

创建 Space 后会生成 API Key，用于数据面操作。配置方式：

**方式一：环境变量配置**

```bash
export HUAWEICLOUD_SDK_MEMORY_API_KEY="your-memory-api-key"
```

**方式二：代码中直接传入**

```python
from agentarts.sdk.memory import MemoryClient

memoryClient = MemoryClient(api_key="your-memory-api-key")
```

## SDK 架构

Memory SDK 提供两种使用模式：

| 模式 | 说明 | 适用场景 |
|------|------|----------|
| Client 模式 | 功能完整的客户端 | 需要控制所有操作的应用场景 |
| Session 模式 | 基于绑定的会话进行记忆管理 | 特定用户/对话场景 |

> **客户端定位**：`MemoryClient` 是**数据面客户端**，仅用于会话、消息与记忆读写；记忆空间（Space）、API Key 等**管理面操作统一使用 `ControlPlaneClient`**。

## 快速开始

### Client 模式示例

```python
import os
import time
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    CreateCoreSpaceRequest,
    CreateCoreSpaceRequestBody,
    ListCoreSpaceMemoriesRequest,
)
from agentarts.sdk.memory import MemoryClient
from agentarts.sdk.memory.inner.config import TextMessage, MemorySearchFilter

assert os.getenv('HUAWEICLOUD_SDK_AK'), "请设置 HUAWEICLOUD_SDK_AK"
assert os.getenv('HUAWEICLOUD_SDK_SK'), "请设置 HUAWEICLOUD_SDK_SK"

def client_mode_example():
    """Client 模式完整示例：管理面用 ControlPlaneClient，数据面用 MemoryClient"""

    # 1. 创建 Space（管理面，统一使用 ControlPlaneClient）
    cp = ControlPlaneClient("cn-southwest-2")
    space = cp.sync_client.create_core_space(
        CreateCoreSpaceRequest(
            body=CreateCoreSpaceRequestBody(
                name="my-memory-space",
                description="示例记忆空间",
                message_ttl_hours=168,
                memory_strategies_builtin=["semantic", "user_preference", "episodic"],
            )
        )
    )
    space_id = space.id
    print(f"Space ID: {space_id}")

    # 2~4. 数据面：会话、消息读写使用 MemoryClient
    with MemoryClient() as memoryClient:
        session_data = memoryClient.create_memory_session(
            space_id=space_id,
            actor_id="user-001",
            assistant_id="assistant-001",
        )
        session_id = session_data.id
        print(f"Session ID: {session_id}")

        messages = [
            TextMessage(role="user", content="你好，我想了解机器学习的基础知识", actor_id="user-001"),
            TextMessage(role="assistant", content="机器学习是人工智能的一个分支，主要研究如何让计算机从数据中学习规律。", actor_id="assistant-001"),
        ]
        memoryClient.add_messages(space_id=space_id, session_id=session_id, messages=messages)
        print("消息添加成功")

        print("\n等待记忆系统处理...")
        time.sleep(30)

        # 5. 查询记忆列表（管理面，统一使用 ControlPlaneClient）
        memories = cp.sync_client.list_core_space_memories(
            ListCoreSpaceMemoriesRequest(space_id=space_id, limit=10)
        )
        print(f"发现 {len(memories.items or [])} 条记忆")

        # 6. 搜索记忆（数据面）
        search_results = memoryClient.search_memories(
            space_id=space_id,
            filters=MemorySearchFilter(query="机器学习", top_k=3),
        )
        print(f"找到 {len(search_results.results)} 条相关记忆")

    return space_id, session_id

if __name__ == "__main__":
    client_mode_example()
```

### Session 模式示例

```python
import os
import time
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import CreateCoreSpaceRequest, CreateCoreSpaceRequestBody
from agentarts.sdk.memory import MemoryClient
from agentarts.sdk.memory.session import MemorySession
from agentarts.sdk.memory.inner.config import TextMessage, MemorySearchFilter

assert os.getenv('HUAWEICLOUD_SDK_AK'), "请设置 HUAWEICLOUD_SDK_AK"
assert os.getenv('HUAWEICLOUD_SDK_SK'), "请设置 HUAWEICLOUD_SDK_SK"

def session_mode_example():
    """Session 模式完整示例：管理面用 ControlPlaneClient，数据面用 MemorySession"""

    # 1. 创建 Space（管理面，统一使用 ControlPlaneClient）
    cp = ControlPlaneClient("cn-southwest-2")
    space = cp.sync_client.create_core_space(
        CreateCoreSpaceRequest(
            body=CreateCoreSpaceRequestBody(
                name="session-mode-space",
                description="Session 模式示例空间",
                message_ttl_hours=168,
                memory_strategies_builtin=["semantic", "user_preference"],
            )
        )
    )
    space_id = space.id
    print(f"Space ID: {space_id}")

    # 2~6. 数据面：会话、消息、记忆读写使用 MemorySession
    with MemoryClient():
        session = MemorySession(
            space_id=space_id,
            actor_id="user-002",
            assistant_id="assistant-002",
        )
        print(f"Session ID: {session.session_id}")

        messages = [
            TextMessage(role="user", content="我是一名 Python 开发者"),
            TextMessage(role="assistant", content="Python 是一门优秀的编程语言！"),
        ]
        session.add_messages(messages)
        print("消息添加成功")

        print("\n等待记忆系统处理...")
        time.sleep(30)

        memories = session.list_memories(limit=10)
        print(f"发现 {len(memories.items)} 条记忆")

        search_results = session.search_memories(
            filters=MemorySearchFilter(query="Python", top_k=3),
        )
        print(f"找到 {len(search_results.results)} 条相关记忆")

    return space_id, session.session_id

if __name__ == "__main__":
    session_mode_example()
```

## 管理面方法调用

> **须知**
>
> 为与华为云SDK保持同步更新，记忆空间管理方法的调用方式发生变更，需使用请求类构造参数，调用后返回对应的响应类。原有调用方式暂时保留，后续不再更新，计划下线，建议您尽快完成切换。

**表1** 记忆空间管理方法对照

| 存量方法（暂时保留） | 新方法 | 说明 |
| --- | --- | --- |
| create_space | **create_core_space** | 创建记忆空间 |
| list_spaces | **list_core_spaces** | 查询记忆空间列表 |
| get_space | **show_core_space** | 获取记忆空间详情 |
| update_space | **update_core_space** | 更新记忆空间 |
| delete_space | **delete_core_space** | 删除记忆空间 |
| list_memories | **list_core_space_memories** | 查询记忆列表 |
| create_api_key | **create_core_space_api_key** | 创建 API Key |

**表2** 记忆空间管理方法请求与响应类

| 新方法 | 请求类 | 响应类 |
| --- | --- | --- |
| create_core_space | CreateCoreSpaceRequest | CreateCoreSpaceResponse |
| list_core_spaces | ListCoreSpacesRequest | ListCoreSpacesResponse |
| show_core_space | ShowCoreSpaceRequest | ShowCoreSpaceResponse |
| update_core_space | UpdateCoreSpaceRequest | UpdateCoreSpaceResponse |
| delete_core_space | DeleteCoreSpaceRequest | DeleteCoreSpaceResponse |
| list_core_space_memories | ListCoreSpaceMemoriesRequest | ListCoreSpaceMemoriesResponse |
| create_core_space_api_key | CreateCoreSpaceApiKeyRequest | CreateCoreSpaceApiKeyResponse |

字段说明、是否必选、取值范围请参见API参考中对应接口页，例如[创建记忆空间](https://support.huaweicloud.com/api-agentarts/CreateCoreSpace.html)。

> **与存量行为的差异**：存量`create_space`会自动创建 API Key 并回填到返回结果，默认`message_ttl_hours=168`、默认开启公网访问；新方法`create_core_space`直接透传请求体，不会自动创建 API Key。存量`list_memories`使用数据面 API Key 认证；新方法`list_core_space_memories`为管理面接口，使用 AK/SK 认证，如需原有数据面过滤/认证行为请继续使用数据面方法。

**等价于存量 create_space 的写法**

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    CreateCoreSpaceApiKeyRequest,
    CreateCoreSpaceNetworkRequestBody,
    CreateCoreSpaceRequest,
    CreateCoreSpaceRequestBody,
)

cp = ControlPlaneClient("cn-southwest-2")
key_resp = cp.sync_client.create_core_space_api_key(CreateCoreSpaceApiKeyRequest())
space_resp = cp.sync_client.create_core_space(
    CreateCoreSpaceRequest(
        body=CreateCoreSpaceRequestBody(
            name="your_space_name",
            message_ttl_hours=168,            # 存量默认 168
            api_key_id=key_resp.id,
            network_access=CreateCoreSpaceNetworkRequestBody(
                public_access_enable=True     # 存量默认开启公网访问
            ),
        )
    )
)
print(space_resp, key_resp.api_key)  # 等价于存量返回结果中的 space + api_key/api_key_id
```

**创建记忆空间**

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    CreateCoreSpaceRequest,
    CreateCoreSpaceRequestBody,
)

cp = ControlPlaneClient("cn-southwest-2")
resp = cp.sync_client.create_core_space(
    CreateCoreSpaceRequest(
        body=CreateCoreSpaceRequestBody(name="your_space_name")
    )
)
print(resp)
```

**查询记忆空间列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreSpacesRequest

resp = cp.sync_client.list_core_spaces(
    ListCoreSpacesRequest(limit=20, offset=0)  # 存量 listSpaces 默认 limit=20、offset=0
)
print(resp.total)
for item in resp.spaces or []:
    print(item.name)
```

**获取详情、更新与删除**

```python
from huaweicloudsdkagentarts.v1 import (
    DeleteCoreSpaceRequest,
    ShowCoreSpaceRequest,
    UpdateCoreSpaceRequest,
    UpdateCoreSpaceRequestBody,
)

detail = cp.sync_client.show_core_space(
    ShowCoreSpaceRequest(space_id="your_space_id")
)
print(detail.body.status)

cp.sync_client.update_core_space(
    UpdateCoreSpaceRequest(
        space_id="your_space_id",
        body=UpdateCoreSpaceRequestBody(
            description="新的描述",
            message_ttl_hours=168,
        ),
    )
)

cp.sync_client.delete_core_space(
    DeleteCoreSpaceRequest(space_id="your_space_id")
)
```

**查询记忆列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreSpaceMemoriesRequest

resp = cp.sync_client.list_core_space_memories(
    ListCoreSpaceMemoriesRequest(space_id="your_space_id", limit=10)   # 替换为真实空间 ID
)
print(resp.total)
for item in resp.items or []:
    print(item)
```

**创建 API Key**

```python
from huaweicloudsdkagentarts.v1 import CreateCoreSpaceApiKeyRequest

resp = cp.sync_client.create_core_space_api_key(CreateCoreSpaceApiKeyRequest())
print(resp.id)
```

响应中的`api_key`为密钥明文，请妥善保存，避免打印或写入日志。

会话管理、消息管理、记忆检索等数据面方法的调用方式不变，无需修改。

---

## API 参考

### MemoryClient 类

#### 初始化

```python
MemoryClient(region_name="cn-southwest-2", api_key=None)
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| region_name | str | 否 | cn-southwest-2 | 华为云区域名称 |
| api_key | str | 否 | None | 数据面 API 密钥，不传入则从环境变量读取 |

**环境变量要求**：
- `HUAWEICLOUD_SDK_AK`：华为云 Access Key
- `HUAWEICLOUD_SDK_SK`：华为云 Secret Key
- `HUAWEICLOUD_SDK_MEMORY_API_KEY`：数据面 API 密钥（可选，也可通过参数传入）

#### Space 管理方法

> 存量方法，后续不再更新，计划下线。建议改用新方法，请参见[管理面方法调用](#管理面方法调用)。


##### create_space

创建记忆空间。

```python
create_space(
    name: str,
    message_ttl_hours: int = 168,
    description: str = None,
    tags: List[Dict] = None,
    memory_strategies_builtin: List[str] = None,
    public_access_enable: bool = True
) -> SpaceInfo
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| name | str | 是 | - | Space 名称，长度 1-128 |
| message_ttl_hours | int | 否 | 168 | 消息 TTL 时间（小时），范围 1-8760 |
| description | str | 否 | None | 描述信息 |
| tags | List[Dict] | 否 | None | 标签列表 |
| memory_strategies_builtin | List[str] | 否 | None | 内置记忆策略列表 |
| public_access_enable | bool | 否 | True | 是否开启公网访问 |

**返回值**：`SpaceInfo` 对象

| 属性 | 类型 | 说明 |
|------|------|------|
| id | str | Space ID |
| name | str | Space 名称 |
| api_key | str | API Key（仅创建时可见） |
| api_key_id | str | API Key ID |
| status | str | Space 状态 |
| created_at | int | 创建时间戳 |

**示例**

```python
from agentarts.sdk.memory import MemoryClient

memory_client = MemoryClient(region_name="cn-southwest-2")

# 创建空间：存量方法自动创建 API Key 并回填到返回结果
space = memory_client.create_space(name="my-space")   # message_ttl_hours 默认 168
space_id = space.id
# space.api_key 为明文 API Key，仅创建时可见，请妥善保存，不要打印到日志

# 列表 / 详情 / 更新 / 删除
memory_client.list_spaces(limit=20)
memory_client.get_space(space_id)
memory_client.update_space(space_id, description="updated")
memory_client.delete_space(space_id)
```

##### list_spaces

列出所有 Space。

```python
list_spaces(limit: int = 20, offset: int = 0) -> SpaceListResponse
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| limit | int | 否 | 20 | 每页数量，范围 1-100 |
| offset | int | 否 | 0 | 偏移量 |

**返回值**：`SpaceListResponse` 对象

##### get_space

获取 Space 详情。

```python
get_space(space_id: str) -> SpaceInfo
```

##### update_space

更新 Space 配置。

```python
update_space(
    space_id: str,
    name: str = None,
    description: str = None,
    message_ttl_hours: int = None
) -> SpaceInfo
```

##### delete_space

删除 Space。

```python
delete_space(space_id: str) -> None
```

#### Session 管理方法

##### create_memory_session

创建 Memory Session。

```python
create_memory_session(
    space_id: str,
    actor_id: str = None,
    assistant_id: str = None,
    meta: Dict = None,
    scope: Dict[str, str] = None
) -> SessionInfo
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| space_id | str | 是 | - | Space ID |
| actor_id | str | 否 | None | 参与者 ID |
| assistant_id | str | 否 | None | 助手 ID |
| meta | Dict | 否 | None | 元数据 |
| scope | Dict[str, str] | 否 | None | 隔离维度键值对（如 `{"project_id": "p1"}`） |

**返回值**：`SessionInfo` 对象

#### 消息管理方法

##### add_messages

添加消息。

```python
add_messages(
    space_id: str,
    session_id: str,
    messages: List[Union[TextMessage, ToolCallMessage, ToolResultMessage]],
    timestamp: int = None,
    idempotency_key: str = None,
    is_force_extract: bool = False,
    custom_extract_prompt: str | None = None
) -> MessageBatchResponse
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| space_id | str | 是 | - | Space ID |
| session_id | str | 是 | - | Session ID |
| messages | List | 是 | - | 消息列表 |
| timestamp | int | 否 | None | 客户端时间戳（毫秒） |
| idempotency_key | str | 否 | None | 幂等键 |
| is_force_extract | bool | 否 | False | 是否强制触发记忆抽取 |
| custom_extract_prompt | str | 否 | None | 本批消息的自定义抽取提示词。最多 5000 个字符，允许空字符串，传入字符串时须设置 `is_force_extract=True`，否则 SDK 抛出状态码为 400 的 `MemoryAPIException`。省略或传 `None` 均表示未提供。 |

**消息类型**：

- `TextMessage`：文本消息
  ```python
  TextMessage(
      role="user",  # user/assistant/system
      content="消息内容",
      actor_id="用户ID",
      assistant_id="助手ID"
  )
  ```

- `ToolCallMessage`：工具调用消息
  ```python
  ToolCallMessage(
      id="调用ID",
      name="工具名称",
      arguments={"参数": "值"}
  )
  ```

- `ToolResultMessage`：工具结果消息
  ```python
  ToolResultMessage(
      tool_call_id="调用ID",
      content="结果内容"
  )
  ```

**逐条控制记忆抽取**：

`TextMessage`、`ToolCallMessage`、`ToolResultMessage` 和底层 `MessageRequest` 均支持
可选字段 `skip_extract: bool | None = None`。该字段位于 `messages[]` 的每条消息上，
与 `role`、`parts` 同级：`True` 表示跳过该消息的记忆抽取，`False` 表示不跳过；
不传或设为 `None` 时，请求不包含该字段，使用数据库默认值 `false`（不跳过抽取）。

```python
messages = [
    TextMessage(role="user", content="这条消息不参与记忆抽取", skip_extract=True),
    TextMessage(role="user", content="我喜欢 Python", skip_extract=False),
    TextMessage(role="assistant", content="收到"),
]
result = client.add_messages(space_id, session_id, messages)
```

新增消息返回的 `result.items`，以及 `get_message`、`list_messages`、
`get_last_k_messages` 返回的 `MessageInfo`，都通过 `skip_extract` 属性保留服务端返回值。
服务端未返回该字段时，该属性默认为 `False`，与数据库默认值一致；显式返回 `null` 时保留为 `None`。
同步、异步 Client 和 Session 均支持上述行为。

##### list_messages

列出消息。

```python
list_messages(
    space_id: str,
    session_id: str = None,
    limit: int = 10,
    offset: int = 0
) -> MessageListResponse
```

#### 记忆管理方法

##### search_memories

搜索记忆。

```python
search_memories(
    space_id: str,
    filters: MemorySearchFilter = None
) -> MemorySearchResponse
```

**MemorySearchFilter 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| query | str | 否 | None | 搜索查询字符串 |
| strategy_type | str | 否 | None | 策略类型过滤 |
| actor_id | str | 否 | None | 参与者 ID 过滤 |
| session_id | str | 否 | None | 会话 ID 过滤 |
| scope | Dict[str, str] | 否 | None | 按隔离维度过滤，键集合须与记录的 `scope_keys` 完全相等，值为 `"*"` 表示该维度不限具体值 |
| top_k | int | 否 | 10 | 返回前 K 个结果 |
| min_score | float | 否 | 0.5 | 最小相关性分数（0-1） |
| only_actived | bool | 否 | False | 是否仅返回当前活跃的记忆；False 返回搜索到的全量记忆 |
| rerank | bool | 否 | True | 搜索记忆时是否开启重排序，默认开启 |

##### list_memories

列出记忆记录。

```python
list_memories(
    space_id: str,
    limit: int = 10,
    offset: int = 0,
    filters: MemoryListFilter = None
) -> MemoryListResponse
```

**MemoryListFilter 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| strategy_type | str | 否 | None | 策略类型过滤 |
| strategy_id | str | 否 | None | 策略实例 ID 过滤 |
| actor_id | str | 否 | None | 参与者 ID 过滤 |
| assistant_id | str | 否 | None | 助手 ID 过滤 |
| session_id | str | 否 | None | 会话 ID 过滤 |
| scope | Dict[str, str] | 否 | None | 按隔离维度过滤（SDK 自动编码为 JSON 查询字符串，支持 `"*"` 通配具体维度值） |
| start_time | int | 否 | None | 起始毫秒时间戳（包含） |
| end_time | int | 否 | None | 结束毫秒时间戳（包含） |

##### get_memory

获取记忆详情。

```python
get_memory(space_id: str, memory_id: str) -> MemoryInfo
```

##### delete_memory

删除记忆记录。

```python
delete_memory(space_id: str, memory_id: str) -> None
```

### MemorySession 类

#### 初始化

```python
MemorySession(
    space_id: str,
    actor_id: str,
    session_id: str = None,
    region_name: str = None,
    api_key: str = None,
    scope: Dict[str, str] = None
)
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| space_id | str | 是 | - | Space ID |
| actor_id | str | 是 | - | 参与者 ID |
| session_id | str | 否 | None | Session ID，不提供时自动创建 |
| region_name | str | 否 | None | 区域名称 |
| api_key | str | 否 | None | 数据面 API 密钥 |
| scope | Dict[str, str] | 否 | None | 自动创建 Session 时绑定的隔离维度取值 |

#### 方法列表

Session 模式下的方法与 Client 模式类似，但自动使用绑定的 space_id 和 session_id：

| 方法 | 说明 |
|------|------|
| add_messages(messages) | 添加消息到当前会话 |
| list_messages(limit, offset) | 列出当前会话的消息 |
| search_memories(filters) | 搜索当前会话的记忆 |
| list_memories(limit, offset, filters) | 列出当前会话的记忆 |
| get_memory(memory_id) | 获取记忆详情 |
| delete_memory(memory_id) | 删除记忆记录 |

### 记忆记录直写与画像 API（新增）

#### create_memory / update_memory — 直写记忆记录

```python
from agentarts.sdk.memory import CreateMemoryRequest, UpdateMemoryRequest

# strategy_id 可从 Space 内置策略或 list_memories 结果获取
memory = client.create_memory("space-id", CreateMemoryRequest(
    content="用户偏好 Java 做后端",
    strategy_type="semantic",
    strategy_id=strategy_id,
    actor_id="user-456",
    meta={"fact": "preference"},
))

# content / meta 至少设置一个
memory = client.update_memory("space-id", memory.id, UpdateMemoryRequest(
    content="用户偏好 Java 和 Kotlin",
))
```

> 说明：记忆记录的 `scope` 键集合必须与写入策略的 `scope_keys` 一致（内置
> semantic 策略的 scope_keys 为空，此时不传 scope）。

#### list_messages 游标分页（新增 order / sort_by / cursor）

```python
# 消息级固定 id（幂等）与 skip_extract（入库但跳过抽取）
batch = client.add_messages("space-id", "session-id", [
    TextMessage(role="user", content="hello", id="fixed-msg-id", skip_extract=True),
])

# 倒序；游标翻页直到 has_more 为 False
page = client.list_messages("space-id", "session-id", limit=2,
                            order="asc", sort_by="seq")
while page.has_more:
    page = client.list_messages("space-id", "session-id", limit=2,
                                order="asc", sort_by="seq", cursor=page.next_cursor)
```

#### 会话增强（新增）

```python
# enable_session_auth：响应携带会话级 api_key（SessionInfo.api_key）
session = client.create_memory_session(
    "space-id", actor_id="user-456",
    scope={"actor_id": "user-456"},   # scope 键须为预置维度或 Space 已登记的自定义维度
    enable_session_auth=True,
)

# session_ids 多值过滤（最多 100 个，逗号拼接）
sessions = client.list_sessions("space-id", session_ids=["s-1", "s-2"])
```

#### 画像记忆 Profile Mem（新增，数据面）

```python
from agentarts.sdk.memory import (
    CreateProfileMemRequest, ProfileMemValue,
    UpdateProfileMemRequest,
)

# scope 为 "维度:值" 分号串联的定位串，键集合须等于模板 scope_keys
profile = client.create_profile_mem("space-id", CreateProfileMemRequest(
    template_id="template-id",
    scope="actor_id:user-456",
    schema=[ProfileMemValue(name="preferred_language", value="java")],
))

profile = client.get_profile_mem("space-id", profile.profile_id)
profiles = client.list_profile_mems("space-id", template_id="template-id",
                                    scope="actor_id:user-456")
profile = client.update_profile_mem("space-id", profile.profile_id,
                                    UpdateProfileMemRequest(
                                        schema=[ProfileMemValue(name="preferred_language",
                                                                value="go")]))
client.delete_profile_mem("space-id", profile.profile_id)
```

#### 画像模板 Profile Template（新增，控制面 AK/SK）

```python
from agentarts.sdk.memory import (
    CreateProfileTemplateRequest, ProfileTemplateSchema,
    UpdateProfileTemplateRequest,
)

template = client.create_profile_template("space-id", CreateProfileTemplateRequest(
    name="user-profile",
    scope_keys=["actor_id"],
    prompt="只记录长期稳定的画像事实",
    schema=[
        ProfileTemplateSchema(name="preferred_language", type="enum",
                              updatable=True, options=["java", "python", "go"]),
        ProfileTemplateSchema(name="response_style", type="text"),
    ],
    enabled=True,
))

template = client.get_profile_template("space-id", template.template_id)   # 含 prompt/schema
templates = client.list_profile_templates("space-id", scope_keys=["actor_id"])
template = client.update_profile_template("space-id", template.template_id,
                                          UpdateProfileTemplateRequest(description="更新"))

# 删除前必须先停用
client.update_profile_template("space-id", template.template_id,
                               UpdateProfileTemplateRequest(enabled=False))
client.delete_profile_template("space-id", template.template_id)
```

> 注意：`profile-templates` 走**控制面**（AK/SK 签名），`profiles` 走**数据面**
> （API Key），两者位于不同端点。`MemorySearchFilter`/`MemoryInfo` 等模型也已
> 补充 `meta` / `scope` 字段；`MemorySearchResponse.records` 提供类型安全的
> 记录列表便捷访问。

## 返回类型说明

### SpaceInfo

| 属性 | 类型 | 说明 |
|------|------|------|
| id | str | Space ID |
| name | str | Space 名称 |
| api_key | str | API Key（仅创建时可见） |
| api_key_id | str | API Key ID |
| description | str | 描述信息 |
| status | str | Space 状态 |
| created_at | int | 创建时间戳 |
| updated_at | int | 更新时间戳 |

### SessionInfo

| 属性 | 类型 | 说明 |
|------|------|------|
| id | str | Session ID |
| space_id | str | Space ID |
| actor_id | str | 参与者 ID |
| assistant_id | str | 助手 ID |
| scope | Dict[str, str] | 该会话绑定的隔离维度取值 |
| created_at | int | 创建时间戳 |

### MemoryInfo

| 属性 | 类型 | 说明 |
|------|------|------|
| id | str | 记忆 ID |
| space_id | str | Space ID |
| content | str | 记忆内容 |
| strategy_type | str | 策略类型 |
| scope | Dict[str, str] | 该记忆记录的各隔离维度取值 |
| created_at | int | 创建时间戳 |

### MessageInfo

| 属性 | 类型 | 说明 |
|------|------|------|
| id | str | 消息 ID |
| session_id | str | 会话 ID |
| role | str | 消息角色 |
| parts | list | 消息内容 |
| created_at | int | 创建时间戳 |

## 错误处理

```python
import logging
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import CreateCoreSpaceRequest, CreateCoreSpaceRequestBody

try:
    cp = ControlPlaneClient("cn-southwest-2")
    space = cp.sync_client.create_core_space(
        CreateCoreSpaceRequest(body=CreateCoreSpaceRequestBody(name="test-space"))
    )
    print(space.id)
except ValueError as e:
    # 参数验证错误
    logging.error(f"参数错误: {e}")
except Exception as e:
    # 网络、认证或其他系统错误
    logging.error(f"系统错误: {e}")
```

## 最佳实践

### 1. 认证信息管理

- 使用环境变量存储 AK/SK，避免硬编码
- 创建 Space 后妥善保存 API Key
- 生产环境建议使用密钥管理服务

### 2. 记忆生成延迟

- 系统需要时间从对话消息中生成记忆
- 发送消息后建议等待 30 秒再进行查询
- 搜索功能需要记忆生成完成才能返回结果

### 3. 资源管理

- 使用上下文管理器（with 语句）自动释放资源
- 开发测试完成后及时清理测试数据
- 删除不再使用的 Space 释放资源

### 4. 参数验证

- Space 名称长度 1-128 字符
- 消息内容最大长度 10000 字符
- actor_id、assistant_id 长度不超过 64 字符

## 常见问题

### Q1: 如何获取 API Key？

创建 Space 时会自动生成 API Key，仅在创建响应中返回一次。请妥善保存。

### Q2: 记忆搜索无结果？

确保：
1. 已等待足够时间让系统生成记忆（建议 30 秒以上）
2. 搜索关键词与对话内容相关
3. Space 状态为 running

### Q3: 认证失败怎么办？

检查：
1. AK/SK 是否正确配置
2. API Key 是否有效
3. 区域配置是否正确

### Q4: 如何选择 Client 或 Session 模式？

- **Client 模式**：需要管理多个 Space 或 Session，或需要完整的控制能力
- **Session 模式**：单一会话场景，代码更简洁
