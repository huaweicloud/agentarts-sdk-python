# Skill 资源管理示例

展示 Agent 如何通过 `SkillManager` 管理运行沙箱中的 Skill：配置工作目录、检查环境、异步安装、查询进度、列出资源、读取 `SKILL.md`，以及按需卸载。读取到的 `SkillContent.instructions` 可加入模型提示词，供 Agent 执行后续任务。

## 准备

在仓库根目录安装 SDK，并准备一个已启动的 Runtime 会话：

```bash
pip install -e .
```

配置以下环境变量：

| 变量 | 说明 | 必需 |
|---|---|---|
| `BEARER_TOKEN` | Runtime 数据面访问令牌 | 是 |
| `AGENTARTS_RUNTIME_DATA_ENDPOINT` | Runtime 数据面地址 | 是 |
| `AGENTARTS_AGENT_NAME` | 目标 Agent 名称 | 是 |
| `AGENTARTS_SESSION_ID` | 已启动的 Runtime 会话 ID | 是 |
| `AGENTARTS_SKILL_ID` | Skill ID，同时作为工作目录下的目录名 | 是 |
| `AGENTARTS_SKILL_DOWNLOAD_URL` | 沙箱可访问的 Skill 下载地址 | 是 |
| `AGENTARTS_WORKSPACE_DIR` | 沙箱内的 Skill 工作目录，默认 `/tmp/agentarts/skills` | 否 |
| `AGENTARTS_ENDPOINT_NAME` | Runtime Endpoint 名称 | 否 |
| `AGENTARTS_SKILL_CHECK_SUM` | 安装包校验值 | 否 |
| `AGENTARTS_SKILL_CHECK_SUM_ALG` | 校验算法，默认 `sha256` | 否 |

下载地址可以是 zip、tar/tar.gz 等归档，也可以是 `SKILL.md` 直链。归档需在根目录或恰好一层子目录中包含 `SKILL.md`。

## 运行

```bash
export BEARER_TOKEN="your-bearer-token"
export AGENTARTS_RUNTIME_DATA_ENDPOINT="https://your-runtime-data-endpoint"
export AGENTARTS_AGENT_NAME="your-agent-name"
export AGENTARTS_SESSION_ID="your-session-id"
export AGENTARTS_SKILL_ID="demo-skill"
export AGENTARTS_SKILL_DOWNLOAD_URL="https://example.com/demo-skill.zip"

python examples/skill_usage/agent_with_skills.py
```

安装是异步的，示例通过同一个 `SkillManager` 实例轮询 `install_progress`，直到进入 `DONE`、`FAIL`、`CANCELLED` 或 `UNKNOWN` 状态。只有 `DONE` 才会继续读取 Skill。

常用选项：

```bash
# 目标 Skill 已存在时显式覆盖
python examples/skill_usage/agent_with_skills.py --force

# 展示 list/get 后卸载；不加该参数时默认保留 Skill 供 Agent 使用
python examples/skill_usage/agent_with_skills.py --uninstall
```

`set_config` 的配置和安装运行记录保存在当前 SDK 进程内，Skill 文件则位于远端沙箱。跨进程调用时，应重新发现并读取沙箱中的 Skill；安装进度和取消操作需要使用持有该安装运行记录的 `SkillManager` 实例。
