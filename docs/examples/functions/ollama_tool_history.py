"""
title: Ollama Tool History Compatibility
description: Close an interrupted tool turn before replaying a user follow-up.
"""


# OpenWebUI filter that repairs interrupted tool turns for Ollama models.
class Filter:
    # Enable the filter by default.
    def __init__(self):
        self.toggle = True

    # Replay the history, closing a dangling tool turn before a user follow-up.
    def request(self, body: dict, __model__: dict | None = None) -> dict:
        # Only touch models served by Ollama.
        if (__model__ or {}).get("owned_by") != "ollama":
            return body

        # Track whether a tool result is still awaiting an assistant reply.
        messages = body.get("messages") or []
        repaired = []
        awaiting_reply = False
        previous_role = None

        # Walk the history in order, inserting a closing assistant turn as needed.
        for message in messages:
            role = message.get("role")
            if role == "user":
                if awaiting_reply and previous_role == "tool":
                    # Close the prior turn in the prompt with an empty assistant turn.
                    repaired.append({"role": "assistant", "content": ""})
                awaiting_reply = True
            elif role == "assistant" and not message.get("tool_calls"):
                awaiting_reply = False

            repaired.append(message)
            if role != "system":
                previous_role = role

        # Return the original body when no repair was inserted.
        if len(repaired) == len(messages):
            return body

        return {**body, "messages": repaired}
