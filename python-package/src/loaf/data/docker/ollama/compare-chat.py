"""Answer prompts with an imported chat model in a private Ollama server. Runs in a container without a network.

usage: compare-chat.py CHAT PROMPTS_JSONL

Each prompt line holds {"messages": [...]}. The script asks for the same settings that the MS-SWIFT evaluation uses
(temperature 0, at most 128 new tokens) and prints one JSON object on standard output: the SHA-256 of the model's GGUF
blob and the answers in prompt order.
"""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

OLLAMA = {**os.environ, "OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_MODELS": "/ollama/models", "OLLAMA_NO_CLOUD": "1",
          "OLLAMA_NOPRUNE": "true", "HOME": "/tmp"}


# Stop with a message on standard error; nothing is printed to standard output.
def fail(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


# Start a private server on the loopback and wait until it answers.
def start_server() -> subprocess.Popen:
    server = subprocess.Popen(["ollama", "serve"], env=OLLAMA, stdout=sys.stderr, stderr=sys.stderr)
    for _ in range(120):
        if server.poll() is not None:
            fail("Ollama exited before it was ready.")
        if subprocess.run(["ollama", "list"], env=OLLAMA, capture_output=True).returncode == 0:
            return server
        time.sleep(1)
    server.terminate()
    fail("Ollama was not ready after 120 seconds.")


# The SHA-256 of the GGUF blob that the model's Modelfile names.
def blob_digest(chat: str) -> str:
    result = subprocess.run(["ollama", "show", "--modelfile", chat], env=OLLAMA, capture_output=True, text=True)
    found = re.search(r"^FROM .*sha256-([0-9a-f]{64})\s*$", result.stdout, re.MULTILINE)
    if result.returncode or not found:
        fail(f"cannot read the model file of {chat}: {result.stderr.strip()}")
    return found.group(1)


# One non-streaming chat request with fixed, reproducible options.
def answer(chat: str, messages: list) -> str:
    body = json.dumps({"model": chat, "messages": messages, "stream": False,
                       "options": {"temperature": 0, "num_predict": 128, "seed": 42}}).encode()
    request = urllib.request.Request("http://127.0.0.1:11434/api/chat", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=900) as response:
        return json.load(response)["message"]["content"]


def main() -> None:
    if len(sys.argv) != 3:
        fail("usage: compare-chat.py CHAT PROMPTS_JSONL")
    chat = sys.argv[1]
    prompts = [json.loads(line)["messages"] for line in Path(sys.argv[2]).read_text(encoding="utf-8").splitlines()
               if line.strip()]
    server = start_server()
    try:
        blob = blob_digest(chat)
        answers = [answer(chat, messages) for messages in prompts]
    finally:
        server.terminate()
        server.wait()
    print(json.dumps({"blob": blob, "answers": answers}))


if __name__ == "__main__":
    main()
