# 如何新增和调用管理面 API

管理面 API（创建、查询、更新、删除云上资源的接口）由华为云SDK包`huaweicloudsdkagentarts`提供。AgentArts SDK 通过`ControlPlaneClient`开放该包的客户端，包中的管理面方法均可直接调用。本文介绍如何调用管理面方法、如何获取新发布的管理面 API，以及如何查询可用方法与字段。

智能体调用、流式输出、文件上传下载等数据面接口的调用方式不变，请参见各服务使用指导。

> **客户端定位**：管理面统一使用 `ControlPlaneClient`；`MemoryClient`、`RuntimeClient`、`CodeInterpreter`、`Browser` 为数据面客户端，不用于管理面。

> **须知**
>
> 为与华为云SDK保持同步更新，管理面方法的调用方式发生变更，需使用请求类构造参数，调用后返回对应的响应类。原有调用方式暂时保留，后续不再更新，计划下线，建议您尽快完成切换。

## 调用管理面方法

调用分为三步：构造客户端、构造请求类并发起调用、读取响应类。

### 1. 构造客户端

```python
from agentarts.sdk.service import ControlPlaneClient

cp = ControlPlaneClient("cn-southwest-2")
```

区域与访问密钥的配置方式与原有方式一致，详见环境变量配置。`verify_ssl`、`timeout`、`retry_times`等可选参数与异常说明请参见[管理面API调用方式变更说明](management_plane_migration.md)。

### 2. 构造请求类并发起调用

请求类从`huaweicloudsdkagentarts.v1`导入，同步调用使用`cp.sync_client`：

```python
from huaweicloudsdkagentarts.v1 import ListCoreRuntimesRequest

resp = cp.sync_client.list_core_runtimes(ListCoreRuntimesRequest(limit=10))
```

### 3. 读取响应类

调用返回对应的响应类，直接通过属性读取字段：

```python
print(resp.total)
for item in resp.items or []:
    print(item.id, item.name, item.status)
```

### 异步调用

异步调用使用`cp.async_client`，方法名以`_async`结尾：

```python
import asyncio

from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import ListCoreRuntimesRequest


async def main():
    cp = ControlPlaneClient("cn-southwest-2")
    resp = await cp.async_client.list_core_runtimes_async(ListCoreRuntimesRequest(limit=10))
    print(resp.total)


asyncio.run(main())
```

## 获取新发布的管理面 API

管理面方法及其请求类、响应类均由`huaweicloudsdkagentarts`包提供。**使用新发布的管理面 API，只需升级该依赖的版本，无需修改 AgentArts SDK 代码**：华为云发布新的管理面 API 并推出对应的`huaweicloudsdkagentarts`版本后，升级依赖即可导入相应的请求类，通过`ControlPlaneClient`直接调用。

某个 API 是否可用，取决于您环境中安装的`huaweicloudsdkagentarts`版本：已安装的版本包含该 API 即可使用；尚未包含时，请升级到包含该 API 的版本。

### 升级依赖

使用 pip：

```bash
pip install --upgrade huaweicloudsdkagentarts
```

使用 uv 管理的环境：

```bash
uv pip install --upgrade huaweicloudsdkagentarts
```

使用 uv 管理的项目（pyproject.toml 与 uv.lock）：

```bash
uv lock --upgrade-package huaweicloudsdkagentarts
uv sync
```

### 确认已安装的版本

```bash
pip show huaweicloudsdkagentarts
```

或在 Python 中查询：

```python
from importlib import metadata

print(metadata.version("huaweicloudsdkagentarts"))
```

确认版本后，在安装目录中查阅目标 API 对应的请求类与字段（见下节），即可构造请求并调用。

## 查询可用方法与字段

- **方法列表**：安装目录下`huaweicloudsdkagentarts/v1/agentarts_client.py`（同步）与`agentarts_async_client.py`（异步）列出了全部可调用的管理面方法。
- **请求类、响应类与字段**：`huaweicloudsdkagentarts/v1/model/`目录下每个类对应一个请求类或响应类，类中的`openapi_types`与`attribute_map`列出了字段名称与类型。也可以在 Python 中直接打印：

```python
from huaweicloudsdkagentarts.v1 import ListCoreRuntimesRequest

print(ListCoreRuntimesRequest.openapi_types)
```

- **字段说明、是否必选、取值范围**：请参见[API参考](https://support.huaweicloud.com/api-agentarts/agentarts_07_0001.html)中对应接口页。
- **存量方法与新方法的对照**：请参见各服务使用指导：[Tools 使用指导](tools_user_guide.md)（代码解释器）、[Gateway 使用指导](gateway_user_guide.md)（网关、网关目标）、[Memory 使用指导](memory_user_guide.md)（记忆空间）、[模型管理使用指导](model_provider_user_guide.md)（模型提供商、模型服务、模型代理）。

## 完整示例

以下示例查询代码解释器列表，并逐个查询代码解释器的标签。其中“查询代码解释器标签”接口（`list_core_code_interpreter_tags`）没有对应的存量方法，直接构造请求类即可调用：

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import (
    ListCoreCodeInterpretersRequest,
    ListCoreCodeInterpreterTagsRequest,
)

cp = ControlPlaneClient("cn-southwest-2")

# 查询代码解释器列表
resp = cp.sync_client.list_core_code_interpreters(
    ListCoreCodeInterpretersRequest(limit=10)
)
print(resp.total_count)

for item in resp.items or []:
    print(item.id, item.name)
    # 查询该代码解释器的标签
    tags_resp = cp.sync_client.list_core_code_interpreter_tags(
        ListCoreCodeInterpreterTagsRequest(code_interpreter_id=item.id)
    )
    for tag in tags_resp.tags or []:
        print(tag.key, tag.value)
```

## 相关文档

- [管理面API调用方式变更说明](management_plane_migration.md)
- 环境变量配置