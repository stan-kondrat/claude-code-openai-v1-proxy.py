#!/usr/bin/env python3

import argparse
from datetime import datetime
import http.client
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse
from urllib.request import urlopen, Request
from urllib.error import URLError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
log = logging.getLogger(__name__)

UPSTREAM_URL = None  # set at startup via --upstream
DEFAULT_MODEL = None  # resolved at startup
LOG_DIR = None  # set at startup via --log-dir


def _extract_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content)


def _write_request_log(method, path, req, resp):
    if not LOG_DIR:
        return
    now = datetime.now()
    ts = now.strftime("%Y-%m-%dT%H-%M-%S.%f")
    safe_path = path.lstrip("/").replace("/", "_").replace("?", "_")
    base = os.path.join(LOG_DIR, f"{ts}_{method}_{safe_path}")
    try:
        with open(f"{base}_request.md", "w") as f:
            messages = req.get("messages", [])
            f.write(f"---\n")
            f.write(f"time: {now.isoformat()}\n")
            f.write(f"method: {method}\n")
            f.write(f"path: {path}\n")
            f.write(f"model: {req.get('model', '')}\n")
            f.write(f"stream: {req.get('stream', False)}\n")
            f.write(f"max_tokens: {req.get('max_tokens', '')}\n")
            f.write(f"messages: {len(messages)}\n")
            f.write(f"---\n")
            for msg in messages:
                role = msg.get("role", "user")
                text = _extract_text(msg.get("content", ""))
                f.write(f"\n## {role}\n\n{text}\n")

        with open(f"{base}_response.md", "w") as f:
            resp_type = resp.get("type", "message")
            if resp_type == "stream":
                text = resp.get("text", "")
            else:
                text = _extract_text(
                    resp.get("content", [{}])[0].get("text", "") if resp.get("content") else ""
                )
            f.write(f"---\n")
            f.write(f"time: {now.isoformat()}\n")
            f.write(f"type: {resp_type}\n")
            f.write(f"chars: {len(text)}\n")
            f.write(f"---\n")
            f.write(f"\n## assistant\n\n{text}\n")
    except Exception as e:
        log.warning("Failed to write request log: %s", e)


class ProxyHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        log.info("%s %s", self.address_string(), format % args)

    @property
    def _path(self):
        return self.path.split("?")[0]

    def _set_headers(self, status=200, content_type='application/json'):
        self.send_response(status)
        self.send_header('Content-type', content_type)
        self.end_headers()

    def do_HEAD(self):
        self._set_headers(200)

    def do_GET(self):
        if self._path == "/v1/models":
            try:
                with urlopen(f"{UPSTREAM_URL}/models") as r:
                    self._set_headers(r.status)
                    self.wfile.write(r.read())
            except Exception as e:
                self._set_headers(500)
                self.wfile.write(json.dumps({"error": str(e)}).encode())
        elif self._path.startswith("/v1/models/"):
            model_id = self._path[len("/v1/models/"):]
            self._set_headers(200)
            self.wfile.write(json.dumps({
                "type": "model",
                "id": model_id,
                "display_name": model_id,
                "created_at": "2025-01-01T00:00:00Z"
            }).encode())
        elif self._path == "/health":
            self._set_headers(200)
            self.wfile.write(json.dumps({"status": "healthy"}).encode())
        else:
            self._set_headers(404)
            self.wfile.write(json.dumps({"error": "Not found"}).encode())

    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)

        try:
            data = json.loads(body)
        except Exception:
            self._set_headers(400)
            self.wfile.write(json.dumps({"error": "Invalid JSON"}).encode())
            return

        if self._path == "/v1/messages":
            self._handle_messages(data)
        elif self._path == "/v1/messages/count_tokens":
            self._handle_count_tokens(data)
        else:
            self._set_headers(404)
            self.wfile.write(json.dumps({"error": "Not found"}).encode())

    def _build_messages(self, data):
        messages = []
        system = data.get("system")
        if system:
            if isinstance(system, str):
                messages.append({"role": "system", "content": system})
            elif isinstance(system, list):
                text = " ".join(b["text"] for b in system if isinstance(b, dict) and b.get("type") == "text")
                if text:
                    messages.append({"role": "system", "content": text})
        for m in data.get("messages", []):
            role = m.get("role", "user")
            content = m.get("content", "")
            if isinstance(content, list):
                content = " ".join(
                    b.get("text", "") for b in content
                    if isinstance(b, dict) and b.get("type") == "text"
                )
            messages.append({"role": role, "content": content})
        return messages

    def _handle_messages(self, data):
        stream = data.get("stream", False)

        payload = {
            "model": DEFAULT_MODEL,
            "messages": self._build_messages(data),
            "max_tokens": data.get("max_tokens", 512),
            "temperature": data.get("temperature", 0.7),
            "stream": stream,
        }

        try:
            req = Request(
                f"{UPSTREAM_URL}/chat/completions",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            log.info("POST %s/chat/completions model=%s stream=%s", UPSTREAM_URL, payload["model"], stream)
            if stream:
                self._stream_response(data)
                return
            else:
                with urlopen(req) as r:
                    resp = json.loads(r.read())
                completion = resp.get("choices", [{}])[0].get("message", {}).get("content", "")
                log.info("completion length=%d chars", len(completion))
                claude_resp = {
                    "id": "msg-proxy",
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "text", "text": completion}],
                    "model": data.get("model", ""),
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0},
                }
                self._set_headers(200)
                self.wfile.write(json.dumps(claude_resp).encode())
                _write_request_log("POST", self._path, data, claude_resp)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            log.error("messages error: %s", e)
            try:
                self._set_headers(500)
                self.wfile.write(json.dumps({"error": str(e)}).encode())
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _stream_response(self, data):
        self.send_response(200)
        self.send_header('Content-type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()

        model = data.get("model", "")

        def emit(event, payload):
            try:
                self.wfile.write(f"event: {event}\ndata: {json.dumps(payload)}\n\n".encode())
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        emit("message_start", {
            "type": "message_start",
            "message": {
                "id": "msg-proxy",
                "type": "message",
                "role": "assistant",
                "content": [],
                "model": model,
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            }
        })
        emit("content_block_start", {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""}
        })

        full_text = ""
        try:
            log.info("stream start model=%s", model)
            parsed = urlparse(f"{UPSTREAM_URL}/chat/completions")
            conn = http.client.HTTPConnection(parsed.hostname, parsed.port)
            body = json.dumps({
                "model": DEFAULT_MODEL,
                "messages": self._build_messages(data),
                "max_tokens": data.get("max_tokens", 512),
                "temperature": data.get("temperature", 0.7),
                "stream": True,
            }).encode()
            conn.request("POST", parsed.path, body=body, headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            while True:
                line = resp.readline()
                if not line:
                    break
                line = line.decode('utf-8').strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    text = json.loads(chunk).get("choices", [{}])[0].get("delta", {}).get("content", "")
                    if text:
                        full_text += text
                        emit("content_block_delta", {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "text_delta", "text": text}
                        })
                except json.JSONDecodeError:
                    pass
            conn.close()
            log.info("stream done chars=%d", len(full_text))
        except (BrokenPipeError, ConnectionResetError):
            log.info("stream: client disconnected")
            return
        except Exception as e:
            log.error("stream error: %s", e)
            emit("error", {"type": "error", "error": {"type": "api_error", "message": str(e)}})
            return

        emit("content_block_stop", {"type": "content_block_stop", "index": 0})
        emit("message_delta", {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 0}
        })
        emit("message_stop", {"type": "message_stop"})
        _write_request_log("POST", self._path, data, {"type": "stream", "text": full_text})

    def _handle_count_tokens(self, data):
        messages = self._build_messages(data)
        text = " ".join(m.get("content", "") for m in messages)
        token_count = max(1, len(text) // 4)
        self._set_headers(200)
        self.wfile.write(json.dumps({"input_tokens": token_count}).encode())


def resolve_model(model_arg):
    global DEFAULT_MODEL
    if model_arg:
        DEFAULT_MODEL = model_arg
        log.info("Using model from --model arg: %s", DEFAULT_MODEL)
        return
    try:
        with urlopen(f"{UPSTREAM_URL}/models") as r:
            data = json.loads(r.read())
        models = data.get("data", data) if isinstance(data, dict) else data
        first = models[0] if models else None
        if first:
            DEFAULT_MODEL = first.get("id") or first.get("name") or str(first)
            log.info("Auto-selected model: %s (from %d available)", DEFAULT_MODEL, len(models))
        else:
            log.warning("No models returned by upstream, model field will be empty")
    except Exception as e:
        log.warning("Could not fetch models from upstream: %s", e)


def run():
    global UPSTREAM_URL, LOG_DIR
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True, help="Address to bind the proxy")
    parser.add_argument("--port", type=int, required=True, help="Port to bind the proxy")
    parser.add_argument("--upstream", required=True, help="Upstream OpenAI-compatible base URL (e.g. http://192.168.64.1:18111/v1)")
    parser.add_argument("--model", default=None, help="Model to use (default: auto-select from upstream /v1/models)")
    parser.add_argument("--log-dir", default=None, help="Directory to write per-request/response log files")
    args = parser.parse_args()

    UPSTREAM_URL = args.upstream.rstrip("/")
    if args.log_dir:
        LOG_DIR = args.log_dir
        os.makedirs(LOG_DIR, exist_ok=True)
        log.info("Request logging to %s", LOG_DIR)
    resolve_model(args.model)

    try:
        server = HTTPServer((args.host, args.port), ProxyHandler)
    except OSError as e:
        if e.errno == 98:  # EADDRINUSE
            log.error("Port %s is already in use. Kill the existing process and retry.", args.port)
            raise SystemExit(1)
        raise
    log.info("Proxy server running on http://%s:%s -> %s", args.host, args.port, UPSTREAM_URL)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down")
        server.server_close()


if __name__ == "__main__":
    run()
