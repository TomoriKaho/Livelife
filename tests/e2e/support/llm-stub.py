"""Local OpenAI-compatible streaming stub for the Agent E2E chain.

This is NOT a language model. It exists only so the real backend can exercise its
real HTTP/SSE path (retrieval -> prompt -> /v1/chat/completions -> SSE deltas).
GET /requests exposes what the backend actually sent so the E2E can assert that
retrieved public records reached the model call.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8899
LOCK = threading.Lock()
REQUESTS = []


def _field(block: str, name: str) -> str:
    for line in block.splitlines():
        line = line.strip()
        if line.startswith(name + ":"):
            return line[len(name) + 1 :].strip()
    return ""


def _reply(messages: list) -> str:
    record = ""
    for message in messages:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, str) and "<record citation='S1'>" in content:
            start = content.index("<record citation='S1'>")
            end = content.find("</record>", start)
            record = content[start:end]
            break
    title = _field(record, "title")
    location = _field(record, "location")
    start_at = _field(record, "activity_start_at")
    if not title:
        return "我没有找到足够的公开资料来回答这个问题。"
    parts = [f"公开资料显示，{title}"]
    if location and location != "未知":
        parts.append(f"地点在{location}")
    if start_at and start_at != "未知":
        parts.append(f"开始时间以页面标注为准（{start_at}）")
    return "，".join(parts) + "。[S1]"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep stdout quiet
        pass

    def _send_json(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/requests"):
            with LOCK:
                self._send_json(200, {"count": len(REQUESTS), "requests": REQUESTS})
            return
        if self.path.startswith("/health"):
            self._send_json(200, {"ok": True})
            return
        if self.path.startswith("/reset"):
            with LOCK:
                REQUESTS.clear()
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/v1/chat/completions"):
            self._send_json(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "bad json"})
            return
        messages = body.get("messages") or []
        last_user = ""
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role") == "user":
                last_user = str(message.get("content") or "")
                break
        joined = "\n".join(str(m.get("content") or "") for m in messages if isinstance(m, dict))
        with LOCK:
            REQUESTS.append(
                {
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "path": self.path,
                    "auth": (self.headers.get("Authorization") or "")[:24],
                    "model": body.get("model"),
                    "stream": body.get("stream"),
                    "stream_options": body.get("stream_options"),
                    "message_count": len(messages),
                    "has_public_records": "<public_records>" in joined,
                    "has_seed_record": "E2E-ACTIVITY" in joined,
                    "last_user_prefix": last_user[:120],
                }
            )
        answer = _reply(messages)
        pieces = [answer[: max(1, len(answer) // 3)], answer[max(1, len(answer) // 3) : max(2, 2 * len(answer) // 3)], answer[max(2, 2 * len(answer) // 3) :]]
        pieces = [p for p in pieces if p] or [answer]
        created = int(time.time())
        model = body.get("model") or "local-e2e-model"

        chunks = []
        for index, piece in enumerate(pieces):
            delta = {"content": piece}
            if index == 0:
                delta["role"] = "assistant"
            chunks.append(
                {
                    "id": "chatcmpl-local-stub",
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
                }
            )
        chunks.append(
            {
                "id": "chatcmpl-local-stub",
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }
        )
        chunks.append(
            {
                "id": "chatcmpl-local-stub",
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [],
                "usage": {
                    "prompt_tokens": max(1, len(joined) // 4),
                    "completion_tokens": max(1, len(answer) // 4),
                    "total_tokens": max(2, (len(joined) + len(answer)) // 4),
                },
            }
        )
        payload = "".join("data: " + json.dumps(c, ensure_ascii=False) + "\n\n" for c in chunks)
        payload += "data: [DONE]\n\n"
        data = payload.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"llm-stub listening on 127.0.0.1:{PORT}", flush=True)
    server.serve_forever()
