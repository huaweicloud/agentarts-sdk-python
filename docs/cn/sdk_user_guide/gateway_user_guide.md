# Gateway SDK 使用指南

## 概述

Gateway SDK 提供网关管理功能，支持创建、配置和管理 MCP（Model Context Protocol）网关及其目标。本文档介绍如何使用 Gateway SDK 进行网关的创建、配置和目标管理。

## 环境要求

- Python 3.10+
- 已安装 AgentArts SDK：`pip install agentarts-sdk`

## 认证配置

### 华为云 AK/SK 认证

Gateway SDK 使用华为云 AK/SK 进行身份认证。请通过以下方式配置：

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

## 快速开始

### 基本用法示例

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    CreateCoreGatewayRequest,
    CreateCoreGatewayRequestBody,
    CreateCoreGatewayTargetRequest,
    CreateCoreGatewayTargetRequestBody,
    ListCoreGatewaysRequest,
)

cp = ControlPlaneClient("cn-southwest-2")

# 创建网关：authorizer_type 为 iam 时必须先创建委托（见下方“等价于存量 create_gateway”示例），
# 并显式提供 agency_name、log_delivery_configuration、outbound_network_configuration
gateway = cp.sync_client.create_core_gateway(
    CreateCoreGatewayRequest(
        body=CreateCoreGatewayRequestBody(
            name="my-gateway",
            description="我的网关",
            protocol_type="mcp",
            authorizer_type="iam",
            agency_name="AgentArtsCoreGateway",
            log_delivery_configuration={"enabled": False},
            outbound_network_configuration={"network_mode": "public"},
        )
    )
)
gateway_id = gateway.gateway_id

# 创建网关目标
target = cp.sync_client.create_core_gateway_target(
    CreateCoreGatewayTargetRequest(
        gateway_id=gateway_id,
        body=CreateCoreGatewayTargetRequestBody(
            name="my-target",
            description="我的目标",
            target_configuration={
                "mcp_server": {
                    "endpoint": "https://example.com/mcp",
                    "server_type": "sse",
                }
            },
        ),
    )
)
print(target.target_id)

# 查询网关列表
resp = cp.sync_client.list_core_gateways(ListCoreGatewaysRequest(limit=10))
print(resp.total)
for item in resp.gateways or []:
    print(item.gateway_id, item.name)
```

> **客户端定位**：`GatewayClient` 是管理面旧封装，新增代码请统一使用 `ControlPlaneClient`；下文 `GatewayClient` 方法仅作存量对照，后续下线。

## 管理面方法调用

> **须知**
>
> 为与华为云SDK保持同步更新，管理面方法的调用方式发生变更，需使用请求类构造参数，调用后返回对应的响应类。原有调用方式暂时保留，后续不再更新，计划下线，建议您尽快完成切换。

**表1** 管理面方法对照

| 存量方法（暂时保留） | 新方法 | 说明 |
| --- | --- | --- |
| create_gateway | **create_core_gateway** | 创建网关 |
| update_gateway | **update_core_gateway** | 更新网关 |
| delete_gateway | **delete_core_gateway** | 删除网关 |
| get_gateway | **show_core_gateway** | 获取网关详情 |
| list_gateways | **list_core_gateways** | 查询网关列表 |
| create_gateway_target | **create_core_gateway_target** | 创建网关目标 |
| update_gateway_target | **update_core_gateway_target** | 更新网关目标 |
| delete_gateway_target | **delete_core_gateway_target** | 删除网关目标 |
| get_gateway_target | **show_core_gateway_target** | 获取网关目标详情 |
| list_gateway_targets | **list_core_gateway_targets** | 查询网关目标列表 |

**表2** 管理面方法请求与响应类

| 新方法 | 请求类 | 响应类 | 参数说明 |
| --- | --- | --- | --- |
| create_core_gateway | CreateCoreGatewayRequest | CreateCoreGatewayResponse | [创建网关](https://support.huaweicloud.com/api-agentarts/CreateCoreGateway.html) |
| update_core_gateway | UpdateCoreGatewayRequest | UpdateCoreGatewayResponse | [网关](https://support.huaweicloud.com/api-agentarts/agentarts_07_0028.html) |
| delete_core_gateway | DeleteCoreGatewayRequest | DeleteCoreGatewayResponse | 同上 |
| show_core_gateway | ShowCoreGatewayRequest | ShowCoreGatewayResponse | 同上 |
| list_core_gateways | ListCoreGatewaysRequest | ListCoreGatewaysResponse | 同上 |
| create_core_gateway_target | CreateCoreGatewayTargetRequest | CreateCoreGatewayTargetResponse | [创建网关目标](https://support.huaweicloud.com/api-agentarts/CreateCoreGatewayTarget.html) |
| update_core_gateway_target | UpdateCoreGatewayTargetRequest | UpdateCoreGatewayTargetResponse | [网关](https://support.huaweicloud.com/api-agentarts/agentarts_07_0028.html) |
| delete_core_gateway_target | DeleteCoreGatewayTargetRequest | DeleteCoreGatewayTargetResponse | 同上 |
| show_core_gateway_target | ShowCoreGatewayTargetRequest | ShowCoreGatewayTargetResponse | 同上 |
| list_core_gateway_targets | ListCoreGatewayTargetsRequest | ListCoreGatewayTargetsResponse | 同上 |

字段说明、是否必选、取值范围请参见[API参考](https://support.huaweicloud.com/api-agentarts/agentarts_07_0028.html)中对应接口页。

**与存量行为的差异与等价写法**

存量`create_gateway`与`create_gateway_target`会在 SDK 内补默认值并编排 IAM 委托；生成接口直接透传请求体。完全等价的写法如下：

```python
import json

from agentarts.sdk.service import ControlPlaneClient, IAMClient
from huaweicloudsdkagentarts.v1 import (
    CoreGatewayCredentialProviderConfiguration,
    CoreGatewayLogDeliveryConfigurationRequestBody,
    CoreGatewayMcpServerTargetConfiguration,
    CoreGatewayOutboundNetworkConfiguration,
    CoreGatewayTargetConfiguration,
    CreateCoreGatewayRequest,
    CreateCoreGatewayRequestBody,
    CreateCoreGatewayTargetRequest,
    CreateCoreGatewayTargetRequestBody,
)

cp = ControlPlaneClient("cn-southwest-2")

# 1) 复刻存量 create_gateway 的 IAM 委托引导（已存在时忽略 409）
iam = IAMClient()
try:
    iam.create_agency_with_policy(
        agency_name="AgentArtsCoreGateway",
        trust_policy=json.dumps({
            "Version": "5.0",
            "Statement": [{
                "Action": ["sts:agencies:assume"],
                "Effect": "Allow",
                "Principal": {"Service": ["service.WorkloadSandboxMetadata"]},
            }],
        }),
        policy_name="AgentArtsCoreGatewayIdentityAgencyPolicy",
    )
except Exception as exc:
    if "409" not in str(exc):
        raise

# 2) 复刻存量 create_gateway 的默认值与委托
resp = cp.sync_client.create_core_gateway(
    CreateCoreGatewayRequest(
        body=CreateCoreGatewayRequestBody(
            name="gateway-xxxxxxxx",          # 存量为 gateway-<8位随机串>
            protocol_type="mcp",
            authorizer_type="iam",
            agency_name="AgentArtsCoreGateway",
            log_delivery_configuration=CoreGatewayLogDeliveryConfigurationRequestBody(
                enabled=False
            ),
            outbound_network_configuration=CoreGatewayOutboundNetworkConfiguration(
                network_mode="public"
            ),
        )
    )
)

# 3) 复刻存量 create_gateway_target 的默认值
cp.sync_client.create_core_gateway_target(
    CreateCoreGatewayTargetRequest(
        gateway_id=resp.gateway_id,
        body=CreateCoreGatewayTargetRequestBody(
            name="target-xxxxxxxx",           # 存量为 target-<8位随机串>
            target_configuration=CoreGatewayTargetConfiguration(
                mcp_server=CoreGatewayMcpServerTargetConfiguration(
                    endpoint="https://example.com/mcp",
                    server_type="sse",
                )
            ),
            credential_provider_configuration=CoreGatewayCredentialProviderConfiguration(
                credential_provider_type="none"
            ),
        ),
    )
)
```

> 存量`update_gateway`与`update_gateway_target`会校验至少提供一个可更新字段；新接口不做客户端校验，请自行保证请求体非空。

**创建网关**

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    CreateCoreGatewayRequest,
    CreateCoreGatewayRequestBody,
)

cp = ControlPlaneClient("cn-southwest-2")
resp = cp.sync_client.create_core_gateway(
    CreateCoreGatewayRequest(
        body=CreateCoreGatewayRequestBody(name="your_gateway_name")
    )
)
print(resp.gateway_id)
```

**查询网关列表**

```python
from huaweicloudsdkagentarts.v1 import ListCoreGatewaysRequest

resp = cp.sync_client.list_core_gateways(ListCoreGatewaysRequest(limit=10))
print(resp.total)
for item in resp.gateways or []:
    print(item.gateway_id, item.name)
```

**获取网关详情与更新**

```python
from huaweicloudsdkagentarts.v1 import (
    ShowCoreGatewayRequest,
    UpdateCoreGatewayRequest,
    UpdateCoreGatewayRequestBody,
)

detail = cp.sync_client.show_core_gateway(
    ShowCoreGatewayRequest(gateway_id="your_gateway_id")
)
print(detail.status, detail.authorizer_type)

cp.sync_client.update_core_gateway(
    UpdateCoreGatewayRequest(
        gateway_id="your_gateway_id",
        body=UpdateCoreGatewayRequestBody(description="新的描述"),
    )
)
```

**删除网关**

```python
from huaweicloudsdkagentarts.v1 import DeleteCoreGatewayRequest

cp.sync_client.delete_core_gateway(
    DeleteCoreGatewayRequest(gateway_id="your_gateway_id")
)
```

**创建网关目标**

```python
from huaweicloudsdkagentarts.v1 import (
    CoreGatewayMcpServerTargetConfiguration,
    CoreGatewayTargetConfiguration,
    CreateCoreGatewayTargetRequest,
    CreateCoreGatewayTargetRequestBody,
)

resp = cp.sync_client.create_core_gateway_target(
    CreateCoreGatewayTargetRequest(
        gateway_id="your_gateway_id",
        body=CreateCoreGatewayTargetRequestBody(
            name="your_target_name",
            target_configuration=CoreGatewayTargetConfiguration(
                mcp_server=CoreGatewayMcpServerTargetConfiguration(
                    endpoint="https://example.com/mcp",
                    server_type="sse",
                )
            ),
        ),
    )
)
print(resp.target.target_id)
```

**查询、获取、更新与删除网关目标**

```python
from huaweicloudsdkagentarts.v1 import (
    DeleteCoreGatewayTargetRequest,
    ListCoreGatewayTargetsRequest,
    ShowCoreGatewayTargetRequest,
    UpdateCoreGatewayTargetRequest,
    UpdateCoreGatewayTargetRequestBody,
)

resp = cp.sync_client.list_core_gateway_targets(
    ListCoreGatewayTargetsRequest(gateway_id="your_gateway_id", limit=10)
)
print(resp.total)
for item in resp.targets or []:
    print(item.target_id, item.name)

detail = cp.sync_client.show_core_gateway_target(
    ShowCoreGatewayTargetRequest(
        gateway_id="your_gateway_id",
        target_id="your_target_id",
    )
)
print(detail.target.status)

cp.sync_client.update_core_gateway_target(
    UpdateCoreGatewayTargetRequest(
        gateway_id="your_gateway_id",
        target_id="your_target_id",
        body=UpdateCoreGatewayTargetRequestBody(description="新的描述"),
    )
)

cp.sync_client.delete_core_gateway_target(
    DeleteCoreGatewayTargetRequest(
        gateway_id="your_gateway_id",
        target_id="your_target_id",
    )
)
```

网关会话、工具调用等数据面方法的调用方式不变，无需修改。

---

## API 参考

### GatewayClient 类

#### 初始化

```python
GatewayClient(verify_ssl: bool = True)
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| verify_ssl | bool | 否 | True | 是否验证 SSL 证书 |

**默认行为**：
- 默认启用 SSL 验证（verify_ssl=True）

### 网关管理方法

> 存量方法，后续不再更新，计划下线。建议改用新方法，请参见[管理面方法调用](#管理面方法调用)。


#### create_gateway

创建新的网关。

```python
create_gateway(
    name: Optional[str] = None,
    description: Optional[str] = None,
    protocol_type: Optional[str] = "mcp",
    authorizer_type: Optional[str] = "iam",
    agency_name: Optional[str] = None,
    authorizer_configuration: Optional[Dict[str, Any]] = None,
    protocol_configuration: Optional[Dict[str, Any]] = None,
    log_delivery_configuration: Optional[Dict[str, Any]] = None,
    outbound_network_configuration: Optional[Dict[str, Any]] = None,
    tags: Optional[List[Dict[str, str]]] = None
) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| name | str | 否 | gateway-{random} | 网关名称 |
| description | str | 否 | None | 网关描述 |
| protocol_type | str | 否 | mcp | 协议类型 |
| authorizer_type | str | 否 | iam | 授权器类型（custom_jwt/iam/api_key） |
| agency_name | str | 否 | None | 代理名称。未提供时自动创建名为 AgentArtsCoreGateway 的代理 |
| authorizer_configuration | Dict | 否 | None | 授权器配置 |
| protocol_configuration | Dict | 否 | None | 协议配置，如 {"mcp": {"search_configuration": {...}}} |
| log_delivery_configuration | Dict | 否 | {"enabled": False} | 日志投递配置 |
| outbound_network_configuration | Dict | 否 | {"network_mode": "public"} | 出站网络配置 |
| tags | List[Dict] | 否 | None | 资源标签列表 |

**返回值**：`RequestResult` 对象

**异常**：`ValueError` - 如果代理创建失败且未提供 agency_name

**示例**

```python
from agentarts.sdk.gateway import GatewayClient

gateway_client = GatewayClient()
result = gateway_client.create_gateway(name="my-gateway", description="测试网关")
gateway_id = result.data["gateway_id"]

# 查询 / 列表 / 更新 / 删除
gateway_client.get_gateway(gateway_id)
gateway_client.list_gateways(name="my-gateway")
gateway_client.update_gateway(gateway_id, description="updated")
gateway_client.delete_gateway(gateway_id)
```

#### update_gateway

更新现有的网关。

```python
update_gateway(
    gateway_id: str,
    description: Optional[str] = None,
    protocol_configuration: Optional[Dict[str, Any]] = None,
    log_delivery_configuration: Optional[Dict[str, Any]] = None,
    tags: Optional[List[Dict[str, str]]] = None
) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |
| description | str | 否 | None | 网关描述 |
| protocol_configuration | Dict | 否 | None | 协议配置 |
| log_delivery_configuration | Dict | 否 | None | 日志投递配置 |
| tags | List[Dict] | 否 | None | 资源标签列表 |

**返回值**：`RequestResult` 对象

**异常**：`ValueError` - 如果所有可选参数均为 None

#### delete_gateway

删除网关。

```python
delete_gateway(gateway_id: str) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |

**返回值**：`RequestResult` 对象

#### get_gateway

获取网关的详细信息。

```python
get_gateway(gateway_id: str) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |

**返回值**：`RequestResult` 对象

#### list_gateways

列出网关，可选择过滤条件。

```python
list_gateways(
    name: Optional[str] = None,
    status: Optional[str] = None,
    gateway_id: Optional[str] = None,
    tag_key_exists: Optional[List[str]] = None,
    tag_key_matches: Optional[List[str]] = None,
    tag_value_matches: Optional[List[str]] = None,
    tag_match_policy: Optional[str] = None,
    limit: Optional[int] = None,
    offset: Optional[int] = None
) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| name | str | 否 | None | 网关名称过滤器 |
| status | str | 否 | None | 网关状态过滤器 |
| gateway_id | str | 否 | None | 网关 ID 过滤器 |
| tag_key_exists | List[str] | 否 | None | 按标签键存在过滤 |
| tag_key_matches | List[str] | 否 | None | 按标签键值对过滤（键） |
| tag_value_matches | List[str] | 否 | None | 按标签键值对过滤（值） |
| tag_match_policy | str | 否 | None | 标签匹配模式（ALL/ANY） |
| limit | int | 否 | None | 结果的最大数量（1-100） |
| offset | int | 否 | None | 分页偏移量 |

**返回值**：`RequestResult` 对象

### 目标管理方法

> 存量方法，后续不再更新，计划下线。建议改用新方法，请参见[管理面方法调用](#管理面方法调用)。


#### create_gateway_target

创建新的网关目标。

```python
create_gateway_target(
    gateway_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    target_configuration: Optional[Dict[str, Any]] = None,
    credential_provider_configuration: Optional[Dict[str, Any]] = None
) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |
| name | str | 否 | target-{random} | 目标名称 |
| description | str | 否 | None | 目标描述 |
| target_configuration | Dict | 否 | None | 目标配置 |
| credential_provider_configuration | Dict | 否 | {"credential_provider_type": "none"} | 凭证提供者配置 |

**返回值**：`RequestResult` 对象

**示例**

```python
result = gateway_client.create_gateway_target(
    gateway_id=gateway_id,
    name="my-target",
    target_configuration={
        "mcp_server": {
            "endpoint": "https://example.com/mcp",
            "server_type": "sse",   # sse 或 streamable_http
        }
    },
)
target_id = result.data["target"]["target_id"]

# 查询 / 更新 / 列表 / 删除
gateway_client.get_gateway_target(gateway_id, target_id)
gateway_client.update_gateway_target(gateway_id, target_id, description="updated")
gateway_client.list_gateway_targets(gateway_id)
gateway_client.delete_gateway_target(gateway_id, target_id)
```

#### update_gateway_target

更新现有的网关目标。

```python
update_gateway_target(
    gateway_id: str,
    target_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    target_configuration: Optional[Dict[str, Any]] = None,
    credential_provider_configuration: Optional[Dict[str, Any]] = None
) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |
| target_id | str | 是 | - | 目标 ID |
| name | str | 否 | None | 目标名称 |
| description | str | 否 | None | 目标描述 |
| target_configuration | Dict | 否 | None | 目标配置 |
| credential_provider_configuration | Dict | 否 | None | 凭证提供者配置 |

**返回值**：`RequestResult` 对象

**异常**：`ValueError` - 如果所有可选参数均为 None

#### delete_gateway_target

删除网关目标。

```python
delete_gateway_target(gateway_id: str, target_id: str) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |
| target_id | str | 是 | - | 目标 ID |

**返回值**：`RequestResult` 对象

#### get_gateway_target

获取网关目标的详细信息。

```python
get_gateway_target(gateway_id: str, target_id: str) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |
| target_id | str | 是 | - | 目标 ID |

**返回值**：`RequestResult` 对象

#### list_gateway_targets

列出网关目标，支持分页。

```python
list_gateway_targets(
    gateway_id: str,
    limit: Optional[int] = None,
    offset: Optional[int] = None
) -> RequestResult
```

**参数说明**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| gateway_id | str | 是 | - | 网关 ID |
| limit | int | 否 | None | 结果的最大数量 |
| offset | int | 否 | None | 分页偏移量 |

**返回值**：`RequestResult` 对象

## 返回类型说明

### RequestResult

所有方法返回的 `RequestResult` 对象具有以下属性：

| 属性 | 类型 | 说明 |
|------|------|------|
| success | bool | 表示请求是否成功 |
| data | dict/list | 响应数据 |
| error | str | 如果请求失败，则为错误消息 |
| status_code | int | HTTP 状态码 |

## 错误处理

```python
import logging
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import CreateCoreGatewayRequest, CreateCoreGatewayRequestBody

try:
    cp = ControlPlaneClient("cn-southwest-2")
    resp = cp.sync_client.create_core_gateway(
        CreateCoreGatewayRequest(body=CreateCoreGatewayRequestBody(name="my-gateway"))
    )
    print(resp.gateway_id)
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
- 生产环境建议使用密钥管理服务
- 定期轮换访问密钥

### 2. 网关命名规范

- 使用有意义的网关名称，便于识别和管理
- 建议使用格式：`{project}-{environment}-{function}`
- 例如：`myapp-prod-api-gateway`

### 3. 授权器配置

- IAM 授权器：适合华为云内部服务调用
- API Key 授权器：适合外部系统集成
- Custom JWT 授权器：适合自定义认证场景

### 4. 网络配置

- 公网模式：适合公网访问场景
- VPC 内网模式：适合内部服务调用，安全性更高

### 5. 资源管理

- 及时清理不再使用的网关和目标
- 使用标签进行资源分类和管理
- 定期检查网关状态和配置

## 常见问题

### Q1: 创建网关时提示代理创建失败？

**原因**：系统自动创建代理失败，可能是权限不足。

**解决方案**：
1. 检查 AK/SK 是否有 IAM 权限
2. 手动创建代理并提供 `agency_name` 参数

### Q2: 更新网关时提示参数错误？

**原因**：未提供任何更新参数。

**解决方案**：
确保至少提供一个更新参数（description等）。

### Q3: 如何选择授权器类型？

根据使用场景选择：
- **iam**：华为云内部服务调用
- **api_key**：外部系统集成，简单易用
- **custom_jwt**：需要自定义认证逻辑

### Q4: 网关创建后无法访问？

**检查项**：
1. 网关状态是否为 running
2. 网络配置是否正确
3. 目标配置是否正确
4. 认证信息是否有效

### Q5: 如何删除网关？

删除网关前确保：
1. 网关下没有正在运行的任务
2. 先删除所有关联的目标
3. 使用 `delete_gateway` 方法删除
