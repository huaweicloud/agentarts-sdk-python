"""Knowledge Base usage example (currently open read APIs).

Prerequisites:
    export HUAWEICLOUD_SDK_AK=your-ak
    export HUAWEICLOUD_SDK_SK=your-sk
    A knowledge base with imported documents (created via console).
"""

from agentarts.sdk import KnowledgeBaseClient

KNOWLEDGE_BASE_ID = "your-knowledge-base-id"


def main():
    with KnowledgeBaseClient(region_name="cn-southwest-2") as client:
        # 1. List chunks (optionally filter by document)
        chunks = client.list_chunks(KNOWLEDGE_BASE_ID, limit=10)
        print(f"total chunks: {chunks.total}")
        for chunk in chunks.items:
            print(f"  [{chunk.id}] {chunk.title}")

        # 2. Get one chunk detail
        if chunks.items:
            detail = client.get_chunk(KNOWLEDGE_BASE_ID, chunks.items[0].id)
            print(f"chunk text: {detail.chunk_text}")

        # 3. Semantic search
        result = client.search(KNOWLEDGE_BASE_ID, query="发票报销流程是什么", top_k=5)
        print(f"hits: {result.total}")
        for hit in result.search_result_list:
            print(f"  [{hit.score:.2f}] {hit.title}: {hit.chunk_text[:80]}")


if __name__ == "__main__":
    main()
