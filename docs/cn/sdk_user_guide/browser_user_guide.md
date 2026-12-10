# Browser SDK 使用指南

## 概述

Browser SDK 提供浏览器沙箱服务的管理与自动化能力，分为两部分：

- **管理面**：浏览器资源与浏览器配置文件（Profile）的创建、查询、更新、删除，标签管理，以及会话的查询与停止。管理面方法通过 `ControlPlaneClient` 使用华为云SDK的请求类构造参数，调用后返回对应的响应类。
- **数据面**：会话的启动、停止与浏览器自动化操作（导航、点击、截图等），由 `Browser` 类提供，调用方式不变。

## 环境要求

- Python 3.10+
- 已安装 AgentArts SDK：`pip install agentarts-sdk`

## 认证配置

### 管理面认证（华为云 AK/SK）

管理面方法使用华为云 AK/SK 进行身份认证，推荐通过环境变量配置：

```bash
export HUAWEICLOUD_SDK_AK="your-access-key"
export HUAWEICLOUD_SDK_SK="your-secret-key"
export HUAWEICLOUD_SDK_REGION="cn-southwest-2"
```

### 数据面认证（API Key）

`Browser` 类的数据面方法默认使用 API Key 认证，可通过环境变量配置：

```bash
export HUAWEICLOUD_SDK_BROWSER_API_KEY="your-api-key"
```

也可以在调用时通过 `api_key` 参数传入。浏览器资源创建时 `auth_type` 为 `IAM` 的，数据面方法使用 IAM 认证，无需传入 `api_key`。

更多环境变量说明请参见环境变量配置。

## 管理面方法调用

> **须知**
>
> 为与华为云SDK保持同步更新，管理面方法的调用方式发生变更，需使用请求类构造参数，调用后返回对应的响应类。原有调用方式暂时保留，后续不再更新，计划下线，建议您尽快完成切换。

管理面方法通过 `ControlPlaneClient` 发起调用：

```python
from agentarts.sdk.service import ControlPlaneClient

cp = ControlPlaneClient("cn-southwest-2")
```

异步调用使用 `cp.async_client`，方法名以 `_async` 结尾。客户端的区域、服务端地址、SSL 校验、超时、重试等配置说明，请参见[管理面API调用方式变更说明](management_plane_migration.md)。

**表1** 存量管理面方法对照

`Browser` 严格定位为**数据面客户端**，仅提供会话与浏览器自动化操作；管理面（浏览器/Profile）统一使用 `ControlPlaneClient`。下表为 `Browser` 的存量管理面方法对照，仅为兼容保留，不推荐使用：

| 存量管理面方法（暂时保留） | 新方法 | 说明 |
| --- | --- | --- |
| create_browser | **create_core_browser** | 创建浏览器。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| list_browsers | **list_core_browsers** | 查询浏览器列表。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| get_browser | **show_core_browser** | 获取浏览器详情。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| update_browser | **update_core_browser** | 更新浏览器。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| delete_browser | **delete_core_browser** | 删除浏览器。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| create_browser_profile | **create_core_browser_profile** | 创建浏览器配置文件。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| list_browser_profiles | **list_core_browser_profiles** | 查询浏览器配置文件列表。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| get_browser_profile | **show_core_browser_profile** | 获取浏览器配置文件详情。存量方法，后续不再更新，计划下线。建议改用新方法。 |
| delete_browser_profile | **delete_core_browser_profile** | 删除浏览器配置文件。存量方法，后续不再更新，计划下线。建议改用新方法。 |

标签管理（浏览器标签、配置文件标签）与会话管理（会话查询、停止）为本次新增开放的管理面方法，没有对应的存量方法，直接使用新的调用方式即可，方法清单见表2。

**表2** 管理面方法请求与响应类

| 分类 | 新方法 | 请求类 | 响应类 |
| --- | --- | --- | --- |
| 浏览器管理 | create_core_browser | CreateCoreBrowserRequest | CreateCoreBrowserResponse |
| 浏览器管理 | show_core_browser | ShowCoreBrowserRequest | ShowCoreBrowserResponse |
| 浏览器管理 | list_core_browsers | ListCoreBrowsersRequest | ListCoreBrowsersResponse |
| 浏览器管理 | update_core_browser | UpdateCoreBrowserRequest | UpdateCoreBrowserResponse |
| 浏览器管理 | delete_core_browser | DeleteCoreBrowserRequest | DeleteCoreBrowserResponse |
| 浏览器标签 | batch_create_core_browser_tags | BatchCreateCoreBrowserTagsRequest | BatchCreateCoreBrowserTagsResponse |
| 浏览器标签 | batch_delete_core_browser_tags | BatchDeleteCoreBrowserTagsRequest | BatchDeleteCoreBrowserTagsResponse |
| 浏览器标签 | list_core_browser_tags | ListCoreBrowserTagsRequest | ListCoreBrowserTagsResponse |
| 浏览器标签 | list_all_core_browser_tags | ListAllCoreBrowserTagsRequest | ListAllCoreBrowserTagsResponse |
| 浏览器标签 | list_core_browsers_by_tags | ListCoreBrowsersByTagsRequest | ListCoreBrowsersByTagsResponse |
| 浏览器标签 | show_core_browser_nums_by_tags | ShowCoreBrowserNumsByTagsRequest | ShowCoreBrowserNumsByTagsResponse |
| 配置文件管理 | create_core_browser_profile | CreateCoreBrowserProfileRequest | CreateCoreBrowserProfileResponse |
| 配置文件管理 | show_core_browser_profile | ShowCoreBrowserProfileRequest | ShowCoreBrowserProfileResponse |
| 配置文件管理 | list_core_browser_profiles | ListCoreBrowserProfilesRequest | ListCoreBrowserProfilesResponse |
| 配置文件管理 | delete_core_browser_profile | DeleteCoreBrowserProfileRequest | DeleteCoreBrowserProfileResponse |
| 配置文件标签 | batch_create_core_browser_profile_tags | BatchCreateCoreBrowserProfileTagsRequest | BatchCreateCoreBrowserProfileTagsResponse |
| 配置文件标签 | batch_delete_core_browser_profile_tags | BatchDeleteCoreBrowserProfileTagsRequest | BatchDeleteCoreBrowserProfileTagsResponse |
| 配置文件标签 | list_core_browser_profile_tags | ListCoreBrowserProfileTagsRequest | ListCoreBrowserProfileTagsResponse |
| 配置文件标签 | list_all_core_browser_profile_tags | ListAllCoreBrowserProfileTagsRequest | ListAllCoreBrowserProfileTagsResponse |
| 配置文件标签 | list_core_browser_profiles_by_tags | ListCoreBrowserProfilesByTagsRequest | ListCoreBrowserProfilesByTagsResponse |
| 配置文件标签 | show_core_browser_profile_nums_by_tags | ShowCoreBrowserProfileNumsByTagsRequest | ShowCoreBrowserProfileNumsByTagsResponse |
| 会话管理 | list_core_browser_sessions | ListCoreBrowserSessionsRequest | ListCoreBrowserSessionsResponse |
| 会话管理 | show_core_browser_session | ShowCoreBrowserSessionRequest | ShowCoreBrowserSessionResponse |
| 会话管理 | stop_core_browser_session | StopCoreBrowserSessionRequest | StopCoreBrowserSessionResponse |

字段说明、是否必选、取值范围请参见[API参考](https://support.huaweicloud.com/api-agentarts/agentarts_07_0001.html)中对应接口页。

### 浏览器管理

**创建浏览器**

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    CreateCoreBrowserRequest,
    CreateCoreBrowserRequestBody,
)

cp = ControlPlaneClient("cn-southwest-2")
resp = cp.sync_client.create_core_browser(
    CreateCoreBrowserRequest(
        body=CreateCoreBrowserRequestBody(
            name="my-browser",
            description="我的浏览器",
            auth_type="API_KEY",
            api_key_name="demo-key",
        )
    )
)
print(resp.id)
```

`auth_type` 取值为 `API_KEY` 或 `IAM`，默认 `IAM`。使用 `API_KEY` 认证时需指定 `api_key_name`。

**查询浏览器列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreBrowsersRequest

resp = cp.sync_client.list_core_browsers(ListCoreBrowsersRequest(limit=10))
print(resp.total_count)
for item in resp.items or []:
    print(item.id, item.name, item.status)
```

响应字段为 `total_count`（总数）与 `items`（浏览器列表）。支持 `name`、`offset`、`limit`、`sort_key`、`sort_dir` 及标签过滤参数。

**获取浏览器详情**

```python
from huaweicloudsdkagentarts.v1 import ShowCoreBrowserRequest

resp = cp.sync_client.show_core_browser(
    ShowCoreBrowserRequest(browser_id="your_browser_id")
)
print(resp.name, resp.status, resp.access_endpoint)
```

**更新浏览器**

```python
from huaweicloudsdkagentarts.v1 import (
    UpdateCoreBrowserRequest,
    UpdateCoreBrowserRequestBody,
    CoreToolsTag,
)

resp = cp.sync_client.update_core_browser(
    UpdateCoreBrowserRequest(
        browser_id="your_browser_id",
        body=UpdateCoreBrowserRequestBody(
            tags=[CoreToolsTag(key="env", value="prod")]
        ),
    )
)
print(resp.id, resp.status)
```

更新接口的请求体当前支持 `observability`、`tags`、`root_ca_certificates` 字段。

**删除浏览器**

```python
from huaweicloudsdkagentarts.v1 import DeleteCoreBrowserRequest

cp.sync_client.delete_core_browser(
    DeleteCoreBrowserRequest(browser_id="your_browser_id")
)
```

### 浏览器标签

**为浏览器添加标签**

```python
from huaweicloudsdkagentarts.v1 import (
    BatchCreateCoreBrowserTagsRequest,
    BatchCreateCoreBrowserTagsRequestBody,
    CoreToolsTagForPostTMS,
)

cp.sync_client.batch_create_core_browser_tags(
    BatchCreateCoreBrowserTagsRequest(
        browser_id="your_browser_id",
        body=BatchCreateCoreBrowserTagsRequestBody(
            tags=[CoreToolsTagForPostTMS(key="env", value="prod")]
        ),
    )
)
```

删除标签使用 `batch_delete_core_browser_tags`，请求体标签类为 `CoreToolsTagForDeleteTMS`。

**查询浏览器标签**

```python
from huaweicloudsdkagentarts.v1 import ListCoreBrowserTagsRequest

resp = cp.sync_client.list_core_browser_tags(
    ListCoreBrowserTagsRequest(browser_id="your_browser_id")
)
for tag in resp.tags or []:
    print(tag.key, tag.value)
```

查询账号下所有浏览器标签使用 `list_all_core_browser_tags`（响应字段为 `total_count` 与 `tags`，每个标签含 `key` 与 `values`）；按标签过滤浏览器使用 `list_core_browsers_by_tags`（响应字段为 `total_count` 与 `resources`）；按标签统计浏览器数量使用 `show_core_browser_nums_by_tags`（响应字段为 `total_count`）。

### 配置文件管理

**创建配置文件**

```python
from huaweicloudsdkagentarts.v1 import (
    CreateCoreBrowserProfileRequest,
    CreateCoreBrowserProfileRequestBody,
)

resp = cp.sync_client.create_core_browser_profile(
    CreateCoreBrowserProfileRequest(
        body=CreateCoreBrowserProfileRequestBody(name="my-profile")
    )
)
print(resp.id)
```

**查询配置文件列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreBrowserProfilesRequest

resp = cp.sync_client.list_core_browser_profiles(
    ListCoreBrowserProfilesRequest(limit=10)
)
print(resp.total_count)
for item in resp.items or []:
    print(item.id, item.name)
```

**获取配置文件详情**

```python
from huaweicloudsdkagentarts.v1 import ShowCoreBrowserProfileRequest

resp = cp.sync_client.show_core_browser_profile(
    ShowCoreBrowserProfileRequest(
        x_hw_agentarts_browser_profile_id="your_profile_id"
    )
)
print(resp.body.id, resp.body.name)
```

请求参数 `x_hw_agentarts_browser_profile_id` 即配置文件 ID。详情内容在响应的 `body` 字段中。删除配置文件使用 `delete_core_browser_profile`，请求参数相同。

配置文件当前不提供更新方法。

### 配置文件标签

配置文件标签方法与浏览器标签方法一一对应，调用方式相同，将请求类替换为表2中对应的配置文件标签类即可，资源 ID 参数为 `x_hw_agentarts_browser_profile_id`（配置文件 ID）。

**为配置文件添加标签**

```python
from huaweicloudsdkagentarts.v1 import (
    BatchCreateCoreBrowserProfileTagsRequest,
    BatchCreateCoreBrowserProfileTagsRequestBody,
    CoreToolsTagForPostTMS,
)

cp.sync_client.batch_create_core_browser_profile_tags(
    BatchCreateCoreBrowserProfileTagsRequest(
        x_hw_agentarts_browser_profile_id="your_profile_id",
        body=BatchCreateCoreBrowserProfileTagsRequestBody(
            tags=[CoreToolsTagForPostTMS(key="env", value="prod")]
        ),
    )
)
```

### 会话管理

会话的创建（`start_session`）是数据面方法，通过 `Browser` 类调用，调用方式不变。本节介绍管理面的会话查询与停止方法。请求参数 `x_hw_agent_arts_code_interpreter_session_id` 即会话 ID。

**查询会话列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreBrowserSessionsRequest

resp = cp.sync_client.list_core_browser_sessions(
    ListCoreBrowserSessionsRequest(browser_id="your_browser_id", limit=10)
)
print(resp.total_count)
for item in resp.items or []:
    print(item.session_id, item.session_name, item.status)
```

支持按 `session_id`、`session_name`、`status` 过滤，`status` 取值为 `RUNNING`、`TERMINATING`、`TERMINATED`。

**获取会话详情**

```python
from huaweicloudsdkagentarts.v1 import ShowCoreBrowserSessionRequest

resp = cp.sync_client.show_core_browser_session(
    ShowCoreBrowserSessionRequest(
        browser_id="your_browser_id",
        x_hw_agent_arts_code_interpreter_session_id="your_session_id",
    )
)
print(resp.session_id, resp.status)
```

**停止会话**

```python
from huaweicloudsdkagentarts.v1 import StopCoreBrowserSessionRequest

cp.sync_client.stop_core_browser_session(
    StopCoreBrowserSessionRequest(
        browser_id="your_browser_id",
        x_hw_agent_arts_code_interpreter_session_id="your_session_id",
    )
)
```

`Browser` 类提供的会话启动、停止与自动化操作等数据面方法的调用方式不变，无需修改。

## 数据面方法

`Browser` 类提供会话启动、停止与浏览器自动化操作等数据面方法，调用方式不变。推荐使用 `browser_session` 上下文管理器，进入时自动启动会话，退出时自动停止会话：

```python
from agentarts.sdk import browser_session

with browser_session(
    "cn-southwest-2",
    "my-browser",
    "my-session",
    api_key="your-api-key",
) as b:
    b.invoke("navigate", {"url": "https://example.com"})
```

`api_key` 未传入时从环境变量 `HUAWEICLOUD_SDK_BROWSER_API_KEY` 读取。数据面服务端地址可通过环境变量 `AGENTARTS_BROWSER_DATA_ENDPOINT` 自定义。

自动化操作统一通过 `invoke(type, action)` 发起，也提供 `navigate`、`mouse_click`、`screenshot` 等便捷方法，支持的操作类型包括：mouse_click、mouse_move、mouse_drag、mouse_scroll、key_press、key_type、key_shortcut、navigate、go_back、go_forward、refresh、get_page_info、screenshot、wait、list_tabs、switch_tab、close_tab、new_tab。

## 相关文档

- [管理面API调用方式变更说明](management_plane_migration.md)
- 环境变量配置