# Proposal: agent-capable Open WebUI defaults

Status: proposed, pending author decision.
Date: 2026-12-02.
ToDo: [core functionality item 2](../../specification/todo.md).
Scope: Open WebUI `v0.13.4-slim` as pinned in `[images] webui_image`, Ollama models served by loaf,
offline and online profiles.

## Recommendation

Loaf already enables the main agent surfaces: native tool calling, which is
Open WebUI's default since v0.10, subagents, Pyodide code execution, MCPO
tools, Open Terminal and SearXNG web search. The remaining gains for local
models do not come from opening more switches. They come from three things.

1. **Fitting agent work into small context windows.** Loaf serves 16384
   tokens by default, and every native request carries the schemas of all
   enabled builtin tools.
2. **Bounding loops.** Open WebUI v0.13 allows 1024 tool calls per answer
   and unlimited subagent rounds by default.
3. **Opening a few useful tools that are off by default and stay local.**

Add a small set of `[webui]` keys that loaf passes as environment variables.
Keep everything that sends data off the host, or that lets non-admins run
server-side Python, off by default.

### Proposed defaults (tier 1: enable now)

| Setting (environment variable) | Open WebUI default | Proposed loaf default | Why |
| --- | --- | --- | --- |
| `DEFAULT_MODEL_PARAMS` | `{}` | `{"function_calling": "native"}` | Native is the default, but stating it keeps restored or imported chats away from Legacy mode, which disables every builtin tool. |
| `DEFAULT_MODEL_METADATA` | `{}` | `{"builtinTools": {"visualizations": true, "tools": false}}` | Turns on local chart and diagram rendering, which is off per model by default. Keeps chat-driven tool creation off: it writes Python that runs inside the WebUI server. Per-model settings still win. |
| `CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS` | `1024` | `64`, `[webui] max_tool_calls` | Small models can repeat calls. 64 rounds covers long terminal sessions and ends runaway loops within minutes instead of hours. `-1` means unlimited. |
| `SUBAGENTS_MAX_ITERATIONS` | unlimited | `32`, `[webui] subagents_max_iterations` | Loaf already limits subagent concurrency to 2 foreground and 1 background. This also limits the rounds of each subagent. |
| `ENABLE_TOOL_SEARCH` | `False` | `True`, `[webui] tool_search` | Loads deferred tool schemas on demand with the local BM25 engine (`TOOL_SEARCH_ENGINE=bm25`), which saves context on every request. Loaf pins the engine so that the Decisions API engine, which calls `https://api.openai.com/v1`, is never selected implicitly. |
| `ENABLE_SKILL_LAZY_LOADING` | `False` | `True` | Sends skill previews and loads full skills only on use, which also saves context. |

Already set by loaf and kept: `ENABLE_SUBAGENTS=true` with its concurrency
limits, `ENABLE_CODE_EXECUTION` and `ENABLE_CODE_INTERPRETER` on Pyodide,
MCPO tool preselection, `TERMINAL_SERVER_CONNECTIONS` (now an alias of
`MACHINE_CONNECTIONS`) and the SearXNG settings. Memories, notes, calendar
and automations are on in Open WebUI by default (`ENABLE_MEMORIES`,
`ENABLE_NOTES`, `ENABLE_CALENDAR`, `ENABLE_AUTOMATIONS`). Loaf leaves them
alone.

### Opt-in keys (tier 2: permissive, off by default)

| Setting | Proposed key | Effect and cost |
| --- | --- | --- |
| `ENABLE_MEMORY_BACKGROUND_REVIEW` | `[webui] memory_review = false` | Lets the model update memories every `MEMORIES_REVIEW_INTERVAL_TURNS` (10) turns without being asked. Each review is an extra inference on the local GPU. |
| `ENABLE_CHANNELS` | `[webui] channels = false` | Shared rooms that models can read and post in. Useful for teams, irrelevant for single users. |
| `USER_PERMISSIONS_FEATURES_AUTOMATIONS` | `[webui] user_automations = false` | Scheduled agent runs for non-admins. Off in Open WebUI; admins always have them. Combine it with `AUTOMATION_MAX_COUNT`, because Open WebUI sets no limit. |
| `USER_PERMISSIONS_WORKSPACE_TOOLS_ACCESS` | not exposed | Lets non-admins create workspace tools, which run as arbitrary Python in the WebUI container on the internal inference, terminal and MCPO networks. Leave it to the admin panel. |
| Terminal access for all users | existing `[terminal_server] webui_access = users` | Already available; the most capable agent tool for every account. |
| `ENABLE_KB_EXEC` | `[webui] kb_exec = false` | Experimental: one `kb_exec` tool browses knowledge bases with shell-like commands. It replaces several file tools and saves context. Enable it after a trial. |

### Keep off (rejected)

| Setting | Reason |
| --- | --- |
| `ENABLE_TOOL_PERMISSIONS_AUTO` and the Decisions API engines | The `Default` engine lets the chat model approve its own calls. The API engine sends tool calls to an external service. |
| `TOOL_SEARCH_ENGINE` other than `bm25` | The same external-service concern. |
| `ENABLE_FORWARD_USER_INFO_HEADERS` | Sends user identity to Ollama and tool servers; it adds no agent capability. |
| `ENABLE_USER_WEBHOOKS` | Only feeds the `notify` tool with outbound webhooks; useless offline. |
| `ENABLE_PYODIDE_FILE_PERSISTENCE` | Relaxes the browser sandbox isolation of the code interpreter. Open Terminal covers persistent files. |
| Coding agents through Open Terminal (ACP) | They need cloud models and keys. They are out of scope for offline use. Revisit when a local ACP agent exists. |
| `ENABLE_TOOL_PERMISSIONS` (manual approval) | Experimental, and it slows unattended agent work. Revisit once it leaves the experimental stage. |

## Models matter more than switches

Builtin tools require native tool calling, which only models with tool
support provide. Open WebUI's own guidance says that models below roughly 30B
often fail multi-step tool chains. For agent work:

- Recommend in [Models](../../loaf/models.md) a tool-capable profile with at least a
  32768-token context, and keep Granite 350M as the smoke-test default.
- Document that each enabled builtin category costs prompt tokens on every
  request. With tool search enabled, deferred schemas are loaded only when
  needed.

## Persistence caveat

Most of these settings are Open WebUI `PersistentConfig` values. The
environment only seeds them on the first start of a WebUI volume; after that
the admin panel's stored value wins. This matches how loaf already documents
its `[webui]` feature keys: "seeds these feature settings when they are
missing". `CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS`, `ENABLE_TOOL_SEARCH`,
`ENABLE_SKILL_LAZY_LOADING` and `ENABLE_KB_EXEC` are read from the environment
at every start, so the loaf keys keep control of them. The guide must say
which keys follow each rule.

## Verification of the claims

Checked on 2026-12-02 against the source inside the locally built
`loaf/open-webui:latest` (Open WebUI v0.13.4-slim), `open_webui/config.py`,
`env.py`, `utils/tools.py` and `utils/models.py`:

- `CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS` defaults to 1024, with `-1` for
  unlimited (`env.py`).
- `ENABLE_TOOL_SEARCH`, `ENABLE_SKILL_LAZY_LOADING`, `ENABLE_CHANNELS`,
  `ENABLE_MEMORY_BACKGROUND_REVIEW`, `ENABLE_TOOL_PERMISSIONS`,
  `ENABLE_USER_WEBHOOKS` and `ENABLE_KB_EXEC` default to `False`.
- `TOOL_SEARCH_ENGINE` defaults to `bm25`, and its Decisions API base URL to
  `https://api.openai.com/v1`.
- `SUBAGENTS_MAX_ITERATIONS` defaults to empty, which means unlimited.
- `USER_PERMISSIONS_WORKSPACE_TOOLS_ACCESS` and
  `USER_PERMISSIONS_FEATURES_AUTOMATIONS` default to `False`.
  `USER_PERMISSIONS_FEATURES_SUBAGENTS`, `_MEMORIES`, `_NOTES` and `_CALENDAR`
  default to `True`.
- Builtin tool categories default to enabled per model, except
  `visualizations` (`False`). `DEFAULT_MODEL_METADATA` keys apply to models
  that lack their own value; `capabilities` are merged.
- `TOOL_OUTPUT_MAX_CHARS`, `ENABLE_AUTOMATION_WEBHOOKS` and
  `AUTOMATION_MAX_CONCURRENT` appear in the current online documentation but
  not in the pinned image. Do not add them before an image upgrade that
  contains them.

Not verified here: model behaviour with these defaults. That needs a chat
run with a tool-capable model on the GPU host, as in the
[fast chat check](../../specification/testing.md).

## Implementation sketch

- `config.py`: the keys `max_tool_calls`, `subagents_max_iterations`,
  `tool_search`, `memory_review`, `channels`, `user_automations` and
  `kb_exec` under `[webui]`, with validators and `compose_variables`
  entries.
- `compose.yml`: the matching environment entries in `x-webui`, plus the fixed
  `DEFAULT_MODEL_PARAMS`, `DEFAULT_MODEL_METADATA`,
  `ENABLE_SKILL_LAZY_LOADING` and `TOOL_SEARCH_ENGINE=bm25`.
- Docs: [Open WebUI settings](../../loaf/open-webui.md#subagents-python-and-media-generation)
  and [Configuration](../../loaf/configuration.md), plus an agent section in
  [Models](../../loaf/models.md).
- Tests: Compose variable mapping and validation in `test_config`, and
  `docker compose config` rendering in the Docker suite.
- Estimated size: about 60 lines of Python and Compose, 40 lines of tests and
  60 lines of documentation.

## Sources

- [Open WebUI environment configuration](https://docs.openwebui.com/reference/env-configuration)
- [Open WebUI tools and builtin tool categories](https://docs.openwebui.com/features/extensibility/plugin/tools)
- [Open WebUI subagents](https://docs.openwebui.com/features/chat-conversations/chat-features/subagents)
- [Open WebUI memory](https://docs.openwebui.com/features/chat-conversations/memory)
- [Open WebUI agentic search](https://docs.openwebui.com/features/chat-conversations/web-search/agentic-search)
- [Server-side tool calling](https://docs.openwebui.com/reference/server-side-tool-calling)
- [Release v0.13.0](https://github.com/open-webui/open-webui/releases/tag/v0.13.0) ·
  [Release v0.13.4](https://github.com/open-webui/open-webui/releases/tag/v0.13.4)
