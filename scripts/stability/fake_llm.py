"""A fake OpenAI-compatible LLM server for failure injection.

Answers POST /v1/chat/completions (streaming or not) after DELAY_S seconds,
or with an HTTP error when STATUS is set. Standard library only, so it runs
inside the backend image on the stack's network:

    docker run -d --name fmstab-fakellm --network fmstab_flowminer \\
        -e DELAY_S=90 -v $PWD/scripts/stability/fake_llm.py:/fake_llm.py:ro \\
        --entrypoint python <backend image> /fake_llm.py

Then point the backend at it with OPENAI_BASE_URL=http://fmstab-fakellm:8080/v1
and set the provider to "openai" in system settings.
"""

from __future__ import annotations

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DELAY_S = float(os.environ.get("DELAY_S", "60"))
STATUS = int(os.environ.get("STATUS", "0"))


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        time.sleep(DELAY_S)
        if STATUS:
            self.send_response(STATUS)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": f"fake error {STATUS}"}}).encode())
            return
        text = f"fake answer after {DELAY_S:.0f}s"
        if body.get("stream"):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            chunk = {"id": "x", "object": "chat.completion.chunk", "created": int(time.time()),
                     "model": "fake", "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        resp = {"id": "x", "object": "chat.completion", "created": int(time.time()), "model": "fake",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(resp).encode())

    def log_message(self, fmt, *args) -> None:  # quieter logs
        print("fake-llm", self.command, self.path, flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
