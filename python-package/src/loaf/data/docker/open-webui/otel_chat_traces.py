"""
title: OpenTelemetry Chat Traces
author: Local AI Ferry
description: Sends one OpenTelemetry GenAI span per chat completion to loaf's insight telemetry collector, which forwards it to the enabled Langfuse and OpenLIT, so that ordinary chats appear next to loaf research runs. Message text is left out unless include_content is on. loaf installs it as a global filter while [insight.telemetry] is enabled.
version: 0.3.0
license: MIT
"""

import hashlib
import json
import secrets
import time
import urllib.request
from typing import Optional

from pydantic import BaseModel, Field


# Encode one value as an OTLP attribute.
def _attribute(key, value):
    # Use the native OTLP type for primitives; stringify other values.
    if isinstance(value, bool):
        encoded = {"boolValue": value}
    elif isinstance(value, int):
        encoded = {"intValue": str(value)}
    elif isinstance(value, float):
        encoded = {"doubleValue": value}
    else:
        encoded = {"stringValue": value if isinstance(value, str) else json.dumps(value)}

    return {"key": key, "value": encoded}


# OpenWebUI filter that exports one GenAI span per chat completion.
class Filter:
    # Valve settings choose the collector target and the exported content.
    class Valves(BaseModel):
        endpoint: str = Field(
            default="http://insight-telemetry:4318/v1/traces",
            description="OTLP/HTTP traces URL: loaf's insight telemetry collector, or another collector's /v1/traces.",
        )
        authorization: str = Field(default="", description="Authorization header value, only for another endpoint that needs one.")
        include_content: bool = Field(default=False, description="Also send the last prompt and the answer.")
        hash_user: bool = Field(default=True, description="Send a SHA-256 of the user ID instead of the ID.")

    # Track request start times keyed by message or chat id.
    def __init__(self):
        self.valves = self.Valves()
        self.started = {}

    # Record the request start time under the best available identifier.
    def inlet(self, body: dict, __metadata__: Optional[dict] = None) -> dict:
        key = (__metadata__ or {}).get("message_id") or (__metadata__ or {}).get("chat_id")
        if key:
            self.started[key] = time.time_ns()

        return body

    # Export on the way out, but never let telemetry break the chat.
    def outlet(self, body: dict, __user__: Optional[dict] = None, __metadata__: Optional[dict] = None) -> dict:
        try:
            self._export(body, __user__ or {}, __metadata__ or {})
        except Exception as exc:  # Telemetry must never break a chat.
            print(f"[otel-chat-traces] export failed: {exc}")

        return body

    # Build and send the span for the completed chat.
    def _export(self, body: dict, user: dict, metadata: dict) -> None:
        # Pick the latest assistant and user turns plus any usage counts.
        messages = body.get("messages") or []
        answer = next((item for item in reversed(messages) if item.get("role") == "assistant"), {})
        prompt = next((item for item in reversed(messages) if item.get("role") == "user"), {})
        usage = answer.get("usage") or {}

        # Resolve timing and anonymize the user id.
        key = metadata.get("message_id") or body.get("chat_id")
        end = time.time_ns()
        start = self.started.pop(key, end) if key else end
        user_id = str(user.get("id", ""))
        if self.valves.hash_user and user_id:
            user_id = hashlib.sha256(user_id.encode()).hexdigest()[:16]

        # Build the GenAI and Langfuse attributes.
        values = {
            "gen_ai.operation.name": "chat", "gen_ai.provider.name": "ollama",
            "gen_ai.request.model": body.get("model", ""), "langfuse.observation.type": "generation",
            "langfuse.observation.model.name": body.get("model", ""),
            "gen_ai.usage.input_tokens": usage.get("prompt_tokens") or usage.get("prompt_eval_count"),
            "gen_ai.usage.output_tokens": usage.get("completion_tokens") or usage.get("eval_count"),
            "session.id": body.get("chat_id") or metadata.get("chat_id"), "user.id": user_id,
            "langfuse.trace.name": "open-webui chat", "langfuse.trace.tags": ["open-webui"],
            "loaf.webui.messages": len(messages),
        }

        # Only attach prompt and answer text when explicitly enabled.
        if self.valves.include_content:
            values["langfuse.observation.input"] = prompt.get("content")
            values["langfuse.observation.output"] = answer.get("content")

        # Assemble the single span and its OTLP resource/scope envelope.
        span = {
            "traceId": secrets.token_hex(16), "spanId": secrets.token_hex(8), "name": f"chat {body.get('model', '')}",
            "kind": 3, "startTimeUnixNano": str(start), "endTimeUnixNano": str(end),
            "attributes": [_attribute(k, v) for k, v in values.items() if v not in (None, "")],
            "status": {"code": 1},
        }
        payload = {"resourceSpans": [{
            "resource": {"attributes": [_attribute("service.name", "open-webui-chats")]},
            "scopeSpans": [{"scope": {"name": "loaf.webui", "version": "1"}, "spans": [span]}],
        }]}

        # Send the OTLP/HTTP JSON payload with an optional authorization header.
        headers = {"Content-Type": "application/json"}
        if self.valves.authorization:
            headers["Authorization"] = self.valves.authorization
        request = urllib.request.Request(self.valves.endpoint, data=json.dumps(payload).encode(), headers=headers)
        urllib.request.urlopen(request, timeout=5).close()
