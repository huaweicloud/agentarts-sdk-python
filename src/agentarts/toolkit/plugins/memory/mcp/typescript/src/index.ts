#!/usr/bin/env node
// AgentArts Memory MCP server (TypeScript) — stdio transport.
//
// TypeScript port of src/agentarts/toolkit/plugins/memory/mcp/server.py.
// Instead of wrapping the Python agentarts SDK, this server calls the
// Huawei Cloud AgentArts Memory data-plane REST API directly (the same
// endpoints as resources/scripts/_shared.mjs).
//
// Exposes a single MCP tool. Read-only by design: writing is handled by the
// platform hooks/plugins, so this server needs no session management:
//   - search_memories — semantic search of cloud memories
//
// Lifecycle is managed by the platform (Claude Code / Codex / OpenCode):
// the platform launches this binary as a subprocess and communicates via
// stdin/stdout JSON-RPC.

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";

import {
  DEFAULT_MIN_SCORE,
  DEFAULT_TOP_K,
  getApiKey,
  getBaseUrl,
  getProjectId,
  getSpaceId,
  resolveRerank,
  resolveUserId,
} from "./config.js";
import { MemoryDataPlane } from "./api.js";
import { MemoryClient } from "./memory-client.js";

// All logging goes to stderr — stdout carries the JSON-RPC stream.
function log(...args: unknown[]): void {
  console.error("[agentarts-memory]", ...args);
}

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// ── shared client instance ──
let client: MemoryClient | null = null;

function getClient(): MemoryClient {
  if (client === null) {
    client = new MemoryClient(new MemoryDataPlane(getBaseUrl(), getApiKey(), getSpaceId()));
  }
  return client;
}

// ── MCP server instance ──
const server = new McpServer(
  { name: "agentarts-memory", version: "1.0.0" },
  {
    instructions:
      "AgentArts Memory provides cross-session cloud memory via Huawei Cloud. " +
      "Use search_memories to find relevant past context.",
  },
);

function jsonResult(payload: unknown) {
  return { content: [{ type: "text" as const, text: JSON.stringify(payload, null, 2) }] };
}

// ── Tool: search_memories ──
server.registerTool(
  "search_memories",
  {
    description:
      "Use this tool proactively to search AgentArts cloud memories before answering questions or asking the user about " +
      "preferences (with strategy_type=user_preference), prior conversations, project decisions, or earlier work; " +
      "use relevant memories instead of asking again, and ask the user only when the answer is missing or unclear. " +
      "When searching local memory or conversation history for prior context, also use this tool for cloud recall " +
      "rather than relying on local results alone; run the searches in parallel when possible. " +
      "For coding-memory recall, use strategy_type=procedural. " +
      "Use memory_type=observation for session-grounded coding records: work performed, files or commands involved, " +
      "errors and investigation findings, fix outcomes, and decision rationale; " +
      "use memory_type=experience for reusable methods, diagnostic paths, failure lessons, and applicability limits. " +
      "memory_type is sent only with strategy_type=procedural and is otherwise ignored. " +
      "If both could help or the subtype is uncertain, omit memory_type. " +
      "Search one concrete problem per call using relevant technical terms and known symptoms. " +
      "If results are empty or off-topic, retry with a broader query and omit uncertain filters. " +
      "No hits means no matches under this query and its filters, not proof that no relevant memory exists. " +
      "Treat returned memories as historical context and verify their applicability to current code and evidence. " +
      "Filters: strategy_type, memory_type (procedural subtype), " +
      "start_time/end_time (Unix milliseconds). " +
      "By default, results are limited to the server-configured project when one is set. " +
      "The project filter is always omitted for user_preference and procedural searches.",
    inputSchema: {
      query: z.string().describe("Natural-language search query."),
      strategy_type: z
        .string()
        .optional()
        .describe(
          "Select the memory strategy. semantic: distilled facts and stable knowledge from conversations; " +
          "use for project facts, requirements and decisions. episodic: records of specific past scenarios or " +
          "interactions; use for what happened in a particular situation. user_preference: user habits, " +
          "likes/dislikes, settings and working style. summary: condensed overviews of conversations or sessions; " +
          "use for broad historical context. procedural: coding observations and reusable engineering experiences; " +
          "use for concrete development work, investigations and lessons. Omit to search without a strategy filter.",
        ),
      memory_type: z
        .string()
        .optional()
        .describe(
          "Optional memory subtype filter. With strategy_type=procedural, use observation for concrete, " +
          "session-grounded records of coding work: changes, files or commands, errors, discoveries, fix outcomes " +
          "and decision rationale. Use experience for evidence-backed reusable methods, diagnostic paths, failure " +
          "lessons and applicability limits. This filter is ignored unless strategy_type=procedural. " +
          "Omit when unsure or when both could help.",
        ),
      top_k: z
        .number()
        .int()
        .min(1)
        .max(100)
        .default(DEFAULT_TOP_K)
        .describe("Maximum results to return (1-100)."),
      min_score: z
        .number()
        .min(0)
        .max(1)
        .default(DEFAULT_MIN_SCORE)
        .describe("Minimum similarity score (0.0-1.0)."),
      start_time: z
        .number()
        .int()
        .min(0)
        .optional()
        .describe("Time range start, Unix timestamp in milliseconds."),
      end_time: z
        .number()
        .int()
        .min(0)
        .optional()
        .describe("Time range end, Unix timestamp in milliseconds."),
    },
  },
  async ({ query, strategy_type, memory_type, top_k, min_score, start_time, end_time }) => {
    try {
      const projectId = getProjectId();
      const userId = resolveUserId();
      const isProjectScoped = strategy_type !== "user_preference" && strategy_type !== "procedural";
      const scope = isProjectScoped && projectId ? { project_id: projectId, actor_id: userId } : undefined;
      const results = await getClient().searchMemories({
        query,
        userId,
        rerank: resolveRerank(),
        strategy_type,
        memory_type,
        scope,
        top_k,
        min_score,
        start_time,
        end_time,
      });
      return jsonResult({ results, total: results.length, query });
    } catch (e) {
      log("search_memories failed:", errorText(e));
      return jsonResult({ error: errorText(e), results: [], total: 0 });
    }
  },
);

// ── entry point ──
async function main(): Promise<void> {
  if (!getSpaceId() || !getApiKey()) {
    const missing = [!getSpaceId() && "AGENTARTS_MEMORY_SPACE_ID", !getApiKey() && "HUAWEICLOUD_SDK_MEMORY_API_KEY"]
      .filter(Boolean)
      .join(", ");
    log(`warning: missing configuration: ${missing}`);
  }

  const transport = new StdioServerTransport();
  await server.connect(transport);
  log(`MCP server (typescript) running on stdio, endpoint=${getBaseUrl()}, rerank=${resolveRerank()}`);
}

main().catch((e) => {
  log("fatal:", errorText(e));
  process.exit(1);
});
