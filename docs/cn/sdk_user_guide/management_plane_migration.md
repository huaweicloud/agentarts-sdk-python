# 管理面API调用方式变更说明

## 变更说明

为与华为云SDK保持同步更新，AgentArts SDK 的**管理面API**（创建、查询、更新、删除云上资源的接口）调用方式发生变更：需使用请求类构造参数，调用后返回对应的响应类。

原有调用方式暂时保留，后续不再更新，计划下线，建议您尽快完成切换。

**智能体调用、流式输出、文件上传下载等数据面接口的调用方式不变**，无需修改。

## 新的调用方式

通过`ControlPlaneClient`获取客户端，使用华为云SDK提供的请求类构造参数并发起调用。

### Python

```python
from agentarts.sdk.service import ControlPlaneClient
from huaweicloudsdkagentarts.v1 import ListCoreRuntimesRequest

cp = ControlPlaneClient("cn-southwest-2")
resp = cp.sync_client.list_core_runtimes(ListCoreRuntimesRequest(limit=10))
print(resp.total)
```

异步调用使用`cp.async_client`，方法名以`_async`结尾。

### Java

```java
import com.huaweicloud.agentarts.sdk.controlplane.ControlPlaneClient;
import com.huaweicloud.sdk.agentarts.v1.model.ListCoreRuntimesRequest;
import com.huaweicloud.sdk.agentarts.v1.model.ListCoreRuntimesResponse;

ControlPlaneClient cp = new ControlPlaneClient("cn-southwest-2");
ListCoreRuntimesResponse resp = cp.getSyncClient()
        .listCoreRuntimes(new ListCoreRuntimesRequest().withLimit(10));
```

异步调用使用`cp.getAsyncClient()`，方法名以`Async`结尾，返回`CompletableFuture`。

Maven 依赖（版本由 BOM 统一管理）：

```xml
<dependency>
    <groupId>com.huaweicloud.agentarts</groupId>
    <artifactId>agentarts-sdk-controlplane</artifactId>
</dependency>
```

## 各服务的方法对照

具体方法名对照、请求类与响应类名称、调用示例，请参见对应服务的使用指导：

- [Tools 使用指导](tools_user_guide.md)（代码解释器）
- [Gateway 使用指导](gateway_user_guide.md)（网关、网关目标）
- [Memory 使用指导](memory_user_guide.md)（记忆空间）
- [模型管理使用指导](model_provider_user_guide.md)（模型提供商、模型服务、模型代理）
- [Runtime 使用指南](runtime_user_guide.md)（Agent 运行时、访问方式、版本、规格、标签）
- [Browser 使用指南](browser_user_guide.md)（浏览器、浏览器配置文件、标签、会话管理）

请求类与响应类的字段说明、是否必选、取值范围，请参见[API参考](https://support.huaweicloud.com/api-agentarts/agentarts_07_0001.html)。

如何升级依赖以获取新发布的管理面 API，以及如何查询可用方法与字段，请参见[如何新增和调用管理面 API](management_plane_api_extension.md)。

## 配置项

区域与访问密钥的配置方式与原有方式一致，支持通过环境变量配置，详见环境变量配置。

| 能力 | Python | Java |
| --- | --- | --- |
| 区域 | 构造入参；为空时从环境变量解析 | 构造入参；为空时从环境变量解析 |
| 服务端地址 | `AGENTARTS_CONTROL_ENDPOINT`环境变量覆盖，否则按区域拼接 | 同左 |
| SSL校验 | `verify_ssl`：`True` / `False` / CA证书路径 | `ignoreSslVerification`，默认校验开启 |
| 超时 | `timeout`，默认30秒 | 构造参数`timeoutSeconds`，默认30秒，作用于连接与读超时 |
| 重试 | `retry_times`，默认0 | `retryTimes`，取值0~30，默认0；配合`withRetry(invoker)`使用，仅对连接异常重试 |

Java 重试示例：

```java
ControlPlaneClient cp = new ControlPlaneClient("cn-southwest-2", false,
        CredentialProviders.defaultBasicProvider(), 30, 3);
var invoker = cp.withRetry(cp.getSyncClient().listCoreRuntimesInvoker(req));
ListCoreRuntimesResponse resp = invoker.invoke();
```

> 未提供项目ID时，SDK会在构造客户端阶段查询项目ID。离线环境或单元测试请设置`HUAWEICLOUD_SDK_PROJECT_ID`以避免该查询。

## 异常说明

调用失败时抛出华为云SDK的异常，不做转换：

| 场景 | Python | Java |
| --- | --- | --- |
| 凭据缺失或不完整 | 凭据链异常 | `IllegalStateException` |
| HTTP非2xx | `ClientRequestException` / `ServerResponseException` | `ServiceResponseException` |
| SSL校验失败 | `ssl.SSLError` | `SSLHandshakeException` |

构造客户端时会输出一条摘要日志（区域、服务端地址、超时、重试、SSL模式、凭据来源类型、SDK版本），**不记录访问密钥、Authorization、token或请求体**。

## 客户端定位

管理面统一使用 `ControlPlaneClient`；以下客户端严格定位为**数据面客户端**，不再承担管理面职责：

| 客户端 | 定位 | 数据面能力 | 管理面 |
| --- | --- | --- | --- |
| `RuntimeClient` | 数据面 | Agent 调用、文件上传下载、会话 | 已迁移到 `ControlPlaneClient` |
| `MemoryClient` | 数据面 | 会话、消息、记忆读写 | 记忆空间/API Key 已迁移到 `ControlPlaneClient` |
| `CodeInterpreter` | 数据面 | 会话、代码/命令执行、文件传输 | 代码解释器 CRUD 已迁移到 `ControlPlaneClient` |
| `Browser` | 数据面 | 会话、浏览器自动化 | 浏览器/Profile 已迁移到 `ControlPlaneClient` |
| `GatewayClient` | 管理面旧封装 | — | 建议直接使用 `ControlPlaneClient` |
| `CustomModelProviderClient` | 管理面旧封装 | — | 建议直接使用 `ControlPlaneClient` |

> 存量管理面方法暂时保留、后续不再更新并计划下线；新增代码请统一使用 `ControlPlaneClient`。数据面调用方式不变。
