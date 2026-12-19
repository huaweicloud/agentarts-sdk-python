# Knowledge Base Usage

Read APIs for Huawei Cloud AgentArts Knowledge Base (currently open endpoints):

| Method | API | Client method |
|---|---|---|
| GET | `/v1/core/knowledge-bases/{id}/chunks` | `list_chunks` |
| GET | `/v1/core/knowledge-bases/{id}/chunks/{chunk_id}` | `get_chunk` |
| POST | `/v1/core/knowledge-bases/{id}/search` | `search` |

Authentication: control plane AK/SK (IAM). Set `HUAWEICLOUD_SDK_AK` / `HUAWEICLOUD_SDK_SK`.

```bash
python knowledge_base_usage.py
```

Async usage:

```python
from agentarts.sdk import AsyncKnowledgeBaseClient

async with AsyncKnowledgeBaseClient(region_name="cn-southwest-2") as client:
    result = await client.search("kb-id", query="报销流程", top_k=5)
```

Knowledge base / document / chunk write APIs will be added when the gateway opens them.
